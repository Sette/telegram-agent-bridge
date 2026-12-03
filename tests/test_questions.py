"""Tests for the AskUserQuestion bridge (no Telegram needed)."""

import json
import threading
import time

from telegram_exec_notifier import questions, server

SINGLE = {"question": "Which framework?", "header": "Framework", "multiSelect": False,
          "options": [{"label": "React", "description": "UI"}, {"label": "Vue", "description": ""}]}
MULTI = {"question": "Which parts?", "header": "Parts", "multiSelect": True,
         "options": [{"label": "A"}, {"label": "B"}, {"label": "C"}]}


class Fake:
    """Records messages and lets a test press buttons once a question is on screen."""

    def __init__(self):
        self.sent, self.edits = [], []

    def send(self, text, markup):
        self.sent.append((text, markup))
        return len(self.sent)

    def edit(self, message_id, text, markup):
        self.edits.append((message_id, text, markup))

    def rid(self, n=0):
        while len(self.sent) <= n:
            time.sleep(0.01)
        return self.sent[n][1]["inline_keyboard"][0][0]["callback_data"].split(":")[1]


def _run(qs, fake, timeout=5):
    out = {}
    thread = threading.Thread(
        target=lambda: out.update(r=questions.ask_all(qs, send=fake.send, edit=fake.edit, timeout=timeout)))
    thread.start()
    return thread, out


def test_format_and_keyboard():
    text = questions.format_question(MULTI, 1, 2)
    assert "(1/2)" in text and "• A" in text and "Confirmar" in text
    kb = questions.keyboard("r1", MULTI, [1])["inline_keyboard"]
    assert kb[1][0]["text"].startswith("☑️") and kb[0][0]["text"].startswith("⬜")
    assert [b["callback_data"] for b in kb[-1]] == ["q:r1:ok", "q:r1:x"]
    assert all(len(b["callback_data"]) <= 64 for row in kb for b in row)


def test_answer_text_joins_labels_and_free_text():
    assert questions.answer_text(MULTI, [2, 0], "other") == "A, C, other"
    assert questions.answer_text(SINGLE, [], "mine") == "mine"


def test_single_select_answer():
    fake = Fake()
    thread, out = _run([SINGLE], fake)
    assert questions.handle_press(f"q:{fake.rid()}:o0")
    thread.join(5)
    assert out["r"] == {"Which framework?": "React"}
    assert fake.edits[-1][1].startswith("✅")


def test_multi_select_needs_confirm_and_toggles():
    fake = Fake()
    thread, out = _run([MULTI], fake)
    rid = fake.rid()
    for op in ("o0", "o2", "o1", "o1"):
        questions.handle_press(f"q:{rid}:{op}")
    questions.handle_press(f"q:{rid}:ok")
    thread.join(5)
    assert out["r"] == {"Which parts?": "A, C"}


def test_confirm_without_selection_is_ignored_until_timeout():
    fake = Fake()
    thread, out = _run([MULTI], fake, timeout=1)
    questions.handle_press(f"q:{fake.rid()}:ok")
    thread.join(5)
    assert out["r"] is None
    assert "Expirou" in fake.edits[-1][1]


def test_other_takes_next_text_message():
    fake = Fake()
    thread, out = _run([SINGLE], fake)
    questions.handle_press(f"q:{fake.rid()}:x")
    time.sleep(0.05)
    assert questions.take_free_text("Svelte")
    thread.join(5)
    assert out["r"] == {"Which framework?": "Svelte"}
    assert not questions.take_free_text("late")


def test_two_questions_are_asked_in_order():
    fake = Fake()
    thread, out = _run([SINGLE, MULTI], fake)
    questions.handle_press(f"q:{fake.rid(0)}:o1")
    questions.handle_press(f"q:{fake.rid(1)}:o0")
    questions.handle_press(f"q:{fake.rid(1)}:ok")
    thread.join(5)
    assert out["r"] == {"Which framework?": "Vue", "Which parts?": "A"}


def test_stale_or_foreign_callbacks_are_not_handled():
    assert not questions.handle_press("q:deadbeef:o0")
    assert not questions.handle_press("p:abc:1")
    assert not questions.handle_press("garbage")


def test_ask_user_question_allows_with_answers(monkeypatch):
    monkeypatch.setattr(server, "ask_questions", lambda qs: {"Which framework?": "React"})
    tool_input = {"questions": [SINGLE]}
    decision = server._ask_permission("AskUserQuestion", tool_input, "/x")
    assert decision["behavior"] == "allow"
    assert decision["updatedInput"]["answers"] == {"Which framework?": "React"}
    assert decision["updatedInput"]["questions"] == [SINGLE]


def test_ask_user_question_denies_without_answer(monkeypatch):
    monkeypatch.setattr(server, "ask_questions", lambda qs: None)
    assert server._ask_permission("AskUserQuestion", {"questions": [SINGLE]}, "/x")["behavior"] == "deny"
    assert server._ask_permission("AskUserQuestion", {}, "/x")["behavior"] == "deny"


def test_set_ask_toggles_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ASK_FLAG", tmp_path / "sub" / "ask-telegram")
    assert "ligado" in server._set_ask("on") and server.ASK_FLAG.exists()
    assert "desligado" in server._set_ask("off") and not server.ASK_FLAG.exists()
    assert "Use /ask" in server._set_ask("maybe")


def test_offer_suggestion_stores_and_runs(monkeypatch):
    sent = []
    monkeypatch.setattr(server, "_telegram", lambda method, payload, **kw: sent.append((method, payload)) or {})
    server._suggestions.clear()
    server._offer_suggestion("  run the tests  ", 1)
    key = next(iter(server._suggestions))
    assert sent[0][1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"s:{key}"
    ran = []
    monkeypatch.setattr(server, "_run_cli", lambda tool, prompt, chat: ran.append((tool, prompt, chat)))
    monkeypatch.setattr(server, "_edit_message", lambda *a, **k: None)
    server._run_suggestion(key, {"chat": {"id": 7}, "message_id": 3})
    time.sleep(0.1)
    assert ran == [("claude", "run the tests", 7)] and not server._suggestions
    server._run_suggestion(key, {"chat": {"id": 7}, "message_id": 3})  # a second press does nothing
    time.sleep(0.05)
    assert len(ran) == 1
