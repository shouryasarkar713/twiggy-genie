"""Found by the live run: on Windows the CLI's temporary folder can still be held when it is removed. Python 3.11.0's
TemporaryDirectory then calls itself until the stack runs out, which ended the chat turn with "Something went wrong"."""
from __future__ import annotations

import asyncio
import json
import os
import sys

from app.genie import claude_cli, confirm_classifier
from app.genie.model_config import ModelConfig


def _refuse_to_remove(monkeypatch):
    real = os.rmdir

    def locked(path, *args, **kwargs):
        if "twiggy-" in str(path):
            raise PermissionError(13, "in use by another process", str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "rmdir", locked)


def test_a_folder_the_cli_still_holds_does_not_break_the_classifier(monkeypatch, tmp_path):
    fake = tmp_path / "claude.py"
    fake.write_text("print('not a result')", encoding="utf-8")
    monkeypatch.setenv("TWIGGY_CLAUDE_COMMAND", json.dumps([sys.executable, str(fake)]))
    monkeypatch.setenv("TWIGGY_CLAUDE_LOG", str(tmp_path / "calls.jsonl"))
    _refuse_to_remove(monkeypatch)
    config = ModelConfig("claude_cli", claude_cli.MODEL, "", source="server")
    result = asyncio.run(confirm_classifier.classify(config, "yes go on", {"items": [["Dosa", 1]], "total": 100}))
    assert result.classification == "AMBIGUOUS"


def test_a_folder_the_cli_still_holds_does_not_break_closing_a_conversation(monkeypatch):
    conversation = claude_cli.ClaudeCLIConversation("system", [], "hello", [], {})
    conversation.work = claude_cli.temporary_folder("twiggy-claude-")
    _refuse_to_remove(monkeypatch)
    asyncio.run(conversation.close())
