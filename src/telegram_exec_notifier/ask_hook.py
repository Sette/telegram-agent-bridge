#!/usr/bin/env python3
"""Claude Code ``PreToolUse`` hook for ``AskUserQuestion``: answer the question on Telegram.

Standard library only, so it runs as ``python3 /path/to/ask_hook.py`` from ``settings.json``.
The hook stays silent (Claude then asks in the terminal as usual) unless the flag file
``~/.config/telegram-exec-notifier/ask-telegram`` exists, the service is reachable and the answer
arrives in time.  Toggle the flag from Telegram with ``/ask on`` and ``/ask off``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen

FLAG = Path.home() / ".config" / "telegram-exec-notifier" / "ask-telegram"


def _answers(questions: list, base: str, timeout: int) -> dict | None:
    request = Request(
        f"{base}/question",
        data=json.dumps({"questions": questions}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=timeout + 30) as response:
        return json.load(response).get("answers")


def main() -> None:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if event.get("tool_name") != "AskUserQuestion" or not FLAG.exists():
        return
    tool_input = event.get("tool_input") or {}
    questions = tool_input.get("questions")
    if not isinstance(questions, list) or not questions:
        return
    base = os.getenv("TELEGRAM_NOTIFIER_URL", "http://127.0.0.1:8765").rstrip("/")
    timeout = int(os.getenv("TELEGRAM_QUESTION_TIMEOUT", "600"))
    try:
        answers = _answers(questions, base, timeout)
    except Exception:  # service down, timeout, bad reply: fall back to the terminal
        return
    if not isinstance(answers, dict) or not answers:
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": "Answered on Telegram",
            "updatedInput": {**tool_input, "answers": answers},
        }
    }))


if __name__ == "__main__":
    main()
