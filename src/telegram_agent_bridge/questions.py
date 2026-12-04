"""Ask Claude's ``AskUserQuestion`` questions on Telegram and collect the answers.

Pure logic with the Telegram calls injected, so it can be tested without a bot.  Each question is
one message with one button per option (toggle buttons plus "Confirmar" for multi-select) and an
"Outro" button that makes the next free-text message the answer.  The result is the ``answers``
object Claude Code expects: question text -> chosen label (several labels joined by ", ").
"""

from __future__ import annotations

import secrets
import threading
from collections.abc import Callable

SendFn = Callable[[str, dict | None], int]  # (text, reply_markup) -> message_id
EditFn = Callable[[int, str, dict | None], None]  # (message_id, text, reply_markup)

_pending: dict[str, dict] = {}
_lock = threading.Lock()
_awaiting_text: list[str] = []  # request id that expects the next free-text message


def format_question(question: dict, position: int, total: int) -> str:
    """Message text: header, question and one line per option with its description."""
    head = f"❓ {question.get('header') or 'Pergunta'}"
    if total > 1:
        head += f" ({position}/{total})"
    lines = [head, str(question.get("question", ""))]
    for option in question.get("options", []):
        desc = option.get("description")
        lines.append(f"• {option.get('label', '')}" + (f" — {desc}" if desc else ""))
    if question.get("multiSelect"):
        lines.append("(escolha várias e toque em Confirmar)")
    return "\n".join(lines)


def keyboard(rid: str, question: dict, selected: list[int]) -> dict:
    """Inline keyboard: options, then Confirmar (multi-select only) and Outro."""
    rows = []
    for j, option in enumerate(question.get("options", [])):
        mark = "☑️ " if j in selected else ("⬜ " if question.get("multiSelect") else "")
        rows.append([{"text": f"{mark}{option.get('label', '')}"[:60], "callback_data": f"q:{rid}:o{j}"}])
    tail = []
    if question.get("multiSelect"):
        tail.append({"text": "✅ Confirmar", "callback_data": f"q:{rid}:ok"})
    tail.append({"text": "✍️ Outro", "callback_data": f"q:{rid}:x"})
    rows.append(tail)
    return {"inline_keyboard": rows}


def answer_text(question: dict, selected: list[int], free_text: str | None) -> str:
    """Labels of the selected options plus any free text, joined with ", "."""
    options = question.get("options", [])
    parts = [str(options[j].get("label", "")) for j in sorted(selected) if 0 <= j < len(options)]
    if free_text:
        parts.append(free_text)
    return ", ".join(parts)


def ask_all(questions: list[dict], *, send: SendFn, edit: EditFn, timeout: int) -> dict | None:
    """Ask each question in turn; ``{question: answer}`` or ``None`` if one is not answered in time."""
    answers: dict[str, str] = {}
    for i, question in enumerate(questions, 1):
        rid = secrets.token_hex(4)
        entry = {"event": threading.Event(), "selected": [], "text": None, "question": question,
                 "message_id": None, "edit": edit, "body": format_question(question, i, len(questions))}
        with _lock:
            _pending[rid] = entry
        try:
            entry["message_id"] = send(entry["body"], keyboard(rid, question, []))
            answered = entry["event"].wait(timeout)
        finally:
            with _lock:
                _pending.pop(rid, None)
                if rid in _awaiting_text:
                    _awaiting_text.remove(rid)
        if not answered:
            edit(entry["message_id"], f"⏱️ Expirou — responda no terminal\n{entry['body']}", None)
            return None
        text = answer_text(question, entry["selected"], entry["text"])
        edit(entry["message_id"], f"✅ {question.get('header') or 'Resposta'}: {text}", None)
        answers[str(question.get("question", ""))] = text
    return answers


def handle_press(data: str) -> bool:
    """Apply a button press (``q:<rid>:<op>``); ``True`` if the data belongs to a live question."""
    parts = data.split(":")
    if len(parts) != 3 or parts[0] != "q":
        return False
    rid, op = parts[1], parts[2]
    with _lock:
        entry = _pending.get(rid)
    if entry is None:
        return False
    question = entry["question"]
    if op.startswith("o") and op[1:].isdigit():
        j = int(op[1:])
        if not 0 <= j < len(question.get("options", [])):
            return True
        if question.get("multiSelect"):
            if j in entry["selected"]:
                entry["selected"].remove(j)
            else:
                entry["selected"].append(j)
            entry["edit"](entry["message_id"], entry["body"], keyboard(rid, question, entry["selected"]))
        else:
            entry["selected"] = [j]
            entry["event"].set()
    elif op == "ok":
        if entry["selected"]:
            entry["event"].set()
    elif op == "x":
        with _lock:
            _awaiting_text[:] = [rid]
        entry["edit"](entry["message_id"], entry["body"] + "\n\n✍️ Envie sua resposta como mensagem.",
                      keyboard(rid, question, entry["selected"]))
    return True


def take_free_text(text: str) -> bool:
    """Give a plain chat message to the question waiting for "Outro"; ``True`` if it was consumed."""
    with _lock:
        if not _awaiting_text:
            return False
        entry = _pending.get(_awaiting_text.pop())
    if entry is None:
        return False
    entry["text"] = text
    entry["event"].set()
    return True
