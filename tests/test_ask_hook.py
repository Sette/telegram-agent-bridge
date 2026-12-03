"""Tests for the AskUserQuestion hook script."""

import io
import json

from telegram_exec_notifier import ask_hook

EVENT = {"tool_name": "AskUserQuestion",
         "tool_input": {"questions": [{"question": "Q?", "header": "H", "options": [{"label": "A"}], "multiSelect": False}]}}


def _run(monkeypatch, capsys, event, flag, answers=None, fail=False):
    monkeypatch.setattr(ask_hook.sys, "stdin", io.StringIO(json.dumps(event)))
    monkeypatch.setattr(ask_hook, "FLAG", flag)

    def fake(questions, base, timeout):
        if fail:
            raise OSError("down")
        return answers

    monkeypatch.setattr(ask_hook, "_answers", fake)
    ask_hook.main()
    return capsys.readouterr().out


def test_answers_become_updated_input(tmp_path, monkeypatch, capsys):
    flag = tmp_path / "flag"
    flag.touch()
    out = json.loads(_run(monkeypatch, capsys, EVENT, flag, {"Q?": "A"}))["hookSpecificOutput"]
    assert out["permissionDecision"] == "allow"
    assert out["updatedInput"]["answers"] == {"Q?": "A"}
    assert out["updatedInput"]["questions"] == EVENT["tool_input"]["questions"]


def test_silent_without_flag_other_tools_timeout_and_failure(tmp_path, monkeypatch, capsys):
    flag = tmp_path / "flag"
    assert _run(monkeypatch, capsys, EVENT, flag, {"Q?": "A"}) == ""  # flag missing
    flag.touch()
    assert _run(monkeypatch, capsys, {**EVENT, "tool_name": "Bash"}, flag, {"Q?": "A"}) == ""
    assert _run(monkeypatch, capsys, EVENT, flag, None) == ""  # no answer in time
    assert _run(monkeypatch, capsys, EVENT, flag, fail=True) == ""  # service down
