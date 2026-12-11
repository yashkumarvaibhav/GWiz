"""The simple chat loop receives conversation history as sqlite3.Row objects
(api/sessions.py passes list_messages() rows straight through when the
planner is off). Helpers must read them with _row_value, not dict.get.
"""
from __future__ import annotations

import json
import sqlite3

import pytest
from google.genai import types

from backend import chat_engine
from backend.llm.providers import LLMResponse


def _rows(messages: list[dict[str, str | None]]) -> list[sqlite3.Row]:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("CREATE TABLE m (role TEXT, content TEXT, view_context_json TEXT, metadata_json TEXT)")
    for message in messages:
        connection.execute(
            "INSERT INTO m VALUES (?, ?, ?, ?)",
            (message["role"], message["content"], message.get("view_context_json"), message.get("metadata_json")),
        )
    return connection.execute("SELECT * FROM m").fetchall()


HISTORY = [
    {"role": "user", "content": "first question"},
    {"role": "assistant", "content": "first answer", "metadata_json": json.dumps({"tool_grounded": True})},
    {"role": "user", "content": "follow-up question", "view_context_json": json.dumps({"service": "gmail"})},
]


def test_row_history_helpers_do_not_raise() -> None:
    rows = _rows(HISTORY)
    assert isinstance(rows[0], sqlite3.Row)
    assert chat_engine._extract_fresh_panel_snapshot(rows) is None
    assert chat_engine._current_user_message_text(rows) == "follow-up question"
    assert chat_engine._extract_turn_attachments(rows) == []
    assert isinstance(chat_engine.prior_assistant_was_tool_grounded(rows), bool)


class _EchoProvider:
    def generate_content(self, *, contents, system_instruction, function_declarations, sampling=None):
        return LLMResponse(text="echo reply", model_content=types.Content(role="model", parts=[types.Part(text="echo reply")]))

    def generate_structured(self, **_: object):
        raise NotImplementedError


def test_llm_turn_accepts_row_history(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chat_engine, "get_llm_provider", lambda: _EchoProvider())
    result = chat_engine._handle_llm_turn(
        user_id="user-rows",
        user_email="rows@example.com",
        granted_scopes=[],
        conversation_history=_rows(HISTORY),
    )
    assert result.assistant_content == "echo reply"
