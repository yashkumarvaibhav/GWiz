"""Contract tests for handle_chat_turn / _run_existing_turn_path purity.

Phase 7 M3.1 (PHASE-07.23). Verifies the load-bearing layering rule:
neither function writes to the messages table. DB persistence stays at
api/sessions.py, never moves into the chat engine. If a future refactor
violates this, the tests fail loudly.

Why this matters: planner sub-turns invoke _run_existing_turn_path
from inside execute_step. If that function writes a message row, the
planner would silently double-write the user message on every step.
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import patch

import pytest

import backend.chat_engine as chat_engine_module
from backend.chat_engine import (
    TurnResult,
    _run_existing_turn_path,
)


# ---------------------------------------------------------------------------
# Purity contract
# ---------------------------------------------------------------------------

def test_handle_chat_turn_does_not_call_append_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """handle_chat_turn must never invoke append_message. The append_message
    function is imported by api/sessions.py, NOT by chat_engine.py."""
    # Confirm the symbol isn't even imported into chat_engine
    assert not hasattr(chat_engine_module, "append_message"), (
        "chat_engine imported append_message — this would break the purity "
        "contract. Persistence must stay in api/sessions.py."
    )


def test_run_existing_turn_path_does_not_call_append_message() -> None:
    """Same contract for the planner-facing alias."""
    assert not hasattr(chat_engine_module, "append_message")


def test_run_existing_turn_path_delegates_to_handle_chat_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_run_existing_turn_path must preserve prior history and append the
    synthetic planner sub-prompt as the current user turn."""
    captured: dict[str, Any] = {}

    def stub(**kwargs: Any) -> TurnResult:
        captured.update(kwargs)
        return TurnResult(assistant_content="x", tool_calls=[])

    monkeypatch.setattr(chat_engine_module, "handle_chat_turn", stub)
    # Re-import the alias from the module dict so the patched version is used
    from backend.chat_engine import _run_existing_turn_path as fresh_alias

    result = fresh_alias(
        user_id="u1",
        user_email="u1@x.x",
        granted_scopes=["scope1"],
        user_message="hi",
        conversation_history=[{"role": "user", "content": "earlier"}],
        parent_user_message_id="msg-123",
    )

    assert isinstance(result, TurnResult)
    assert captured["user_id"] == "u1"
    assert captured["user_email"] == "u1@x.x"
    assert list(captured["granted_scopes"]) == ["scope1"]
    assert captured["user_message"] == "hi"
    assert [m["content"] for m in captured["conversation_history"]] == ["earlier", "hi"]
    # parent_user_message_id is consumed by the alias (not forwarded), so
    # handle_chat_turn's signature stays unchanged.
    assert "parent_user_message_id" not in captured


def test_alias_accepts_parent_user_message_id_without_crashing() -> None:
    """The kwarg exists in the alias signature and is silently dropped
    for now (M3.4+ will plumb it through to telemetry tags)."""
    with patch.object(chat_engine_module, "handle_chat_turn") as stub:
        stub.return_value = TurnResult(assistant_content="", tool_calls=[])
        _run_existing_turn_path(
            user_id="u",
            user_email="u@x.x",
            granted_scopes=[],
            user_message="m",
            conversation_history=[],
            parent_user_message_id="parent-msg-99",
        )
        # handle_chat_turn must NOT receive parent_user_message_id (its
        # signature is unchanged); the alias consumes the kwarg silently.
        kwargs = stub.call_args.kwargs
        assert "parent_user_message_id" not in kwargs
        assert kwargs["conversation_history"] == [{"role": "user", "content": "m"}]


def test_alias_default_parent_user_message_id_is_none() -> None:
    """Callers that don't pass parent_user_message_id get the existing
    handle_chat_turn behavior unchanged."""
    with patch.object(chat_engine_module, "handle_chat_turn") as stub:
        stub.return_value = TurnResult(assistant_content="", tool_calls=[])
        _run_existing_turn_path(
            user_id="u", user_email="u@x.x", granted_scopes=[],
            user_message="m", conversation_history=[],
        )
        assert stub.called
        assert "parent_user_message_id" not in stub.call_args.kwargs
        assert stub.call_args.kwargs["conversation_history"] == [{"role": "user", "content": "m"}]


def test_alias_does_not_duplicate_current_user_message() -> None:
    """Public-style callers may already include the current user turn in
    history. The planner alias should not duplicate it."""
    with patch.object(chat_engine_module, "handle_chat_turn") as stub:
        stub.return_value = TurnResult(assistant_content="", tool_calls=[])
        _run_existing_turn_path(
            user_id="u",
            user_email="u@x.x",
            granted_scopes=[],
            user_message="m",
            conversation_history=[{"role": "user", "content": "m"}],
        )
        assert stub.call_args.kwargs["conversation_history"] == [{"role": "user", "content": "m"}]


# ---------------------------------------------------------------------------
# Public surface assertion — the planner can import _run_existing_turn_path
# ---------------------------------------------------------------------------

def test_run_existing_turn_path_is_importable_from_chat_engine() -> None:
    from backend.chat_engine import _run_existing_turn_path as alias
    assert callable(alias)


def test_handle_chat_turn_is_importable_from_chat_engine() -> None:
    from backend.chat_engine import handle_chat_turn as direct
    assert callable(direct)


def test_handle_chat_turn_logs_provider_failure_and_keeps_fallback_reply(caplog: pytest.LogCaptureFixture) -> None:
    user_message = "Can you help with my private project outline?"
    provider_error = RuntimeError("Provider unavailable")

    with patch.object(chat_engine_module, "get_llm_provider") as get_provider:
        provider = get_provider.return_value
        provider.generate_content.side_effect = provider_error
        result = chat_engine_module.handle_chat_turn(
            user_id="u1",
            user_email="u1@example.com",
            granted_scopes=[],
            user_message=user_message,
            conversation_history=[{"role": "user", "content": user_message}],
        )
        provider.generate_content.assert_called_once()

    assert result == TurnResult(
        assistant_content="I could not reach the configured LLM planner right now. Please try again in a moment.",
        tool_calls=[],
    )
    [record] = [record for record in caplog.records if record.name == chat_engine_module.__name__]
    assert record.levelno == logging.ERROR
    assert record.getMessage() == "LLM chat turn failed. Trying the read-only fallback."
    assert record.exc_info is not None and record.exc_info[1] is provider_error
    assert user_message not in caplog.text
