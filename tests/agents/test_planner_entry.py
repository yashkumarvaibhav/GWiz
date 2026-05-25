"""Tests for backend/agents/planner.process_turn.

Phase 7 M2.3. Verifies:
- A planner_runs row is created keyed on user_message_id.
- With M2.2's always-bypass: handle_chat_turn is invoked, the run is
  marked completed with reason=bypassed.
- The TurnResult returned matches handle_chat_turn's output (no extra
  metadata for the bypass path — only fallback path tags _planner_fallback).
- On planner exception (RecursionError or generic): fallback fires,
  run marked failed, TurnResult.metadata['_planner_fallback']=True with
  the right category.
- GraphInterrupt propagates (control flow, NOT a failure).
- Pending interrupted_clarify runs from the same session get marked
  abandoned when a new turn starts.
- Pending interrupted_confirm runs are NOT auto-abandoned (PHASE-07.14).
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from langgraph.errors import GraphInterrupt

import backend.agents.planner as planner_module
from backend.agents import planner as planner_mod
from backend.agents.saver import _reset_for_tests as reset_saver
from backend.agents.saver import setup_saver
from backend.chat_engine import TurnResult
from backend.config.config import get_settings
from backend.persistence.db import connect, initialize_database
from backend.persistence.planner_runs import (
    create_planner_run,
    get_planner_run,
    list_runs_for_session,
    update_status,
)


@pytest.fixture
def temp_db_with_saver(monkeypatch: pytest.MonkeyPatch) -> Path:
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "planner_test.db"
    get_settings.cache_clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "database_path", db_path, raising=True)
    initialize_database()
    reset_saver()
    setup_saver()
    planner_mod._reset_for_tests()
    yield db_path
    planner_mod._reset_for_tests()
    reset_saver()
    get_settings.cache_clear()


def _seed_user_session_message(
    user_id: str = "u1", session_id: str = "s1", message_id: str = "m1"
) -> None:
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, user_id + "-sub", f"{user_id}@x.x", user_id, None, now),
        )
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, user_id, "T", now, now),
        )
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            (message_id, session_id, "user", "hi", now),
        )
        conn.commit()
    finally:
        conn.close()


def _stub_handle_chat_turn(
    monkeypatch: pytest.MonkeyPatch,
    *,
    assistant_content: str = "stub-response",
    metadata: dict | None = None,
) -> dict:
    """Patch backend.agents.planner.handle_chat_turn to return a known result.

    Returns a dict tracking call info that the test can assert against.
    """
    call_log: dict = {"called": False, "kwargs": None}

    def stub(**kwargs):  # type: ignore[no-untyped-def]
        call_log["called"] = True
        call_log["kwargs"] = kwargs
        return TurnResult(
            assistant_content=assistant_content,
            tool_calls=[],
            metadata=metadata,
        )

    monkeypatch.setattr(planner_module, "handle_chat_turn", stub)
    return call_log


# ---------------------------------------------------------------------------
# Bypass happy path (M2.2 stub returns bypass=True for every invocation)
# ---------------------------------------------------------------------------


def test_bypass_creates_planner_run_and_calls_simple_loop(
    temp_db_with_saver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_user_session_message()
    call_log = _stub_handle_chat_turn(monkeypatch, assistant_content="hello from bypass")

    result = planner_module.process_turn(
        user_id="u1",
        user_email="u1@x.x",
        granted_scopes=[],
        session_id="s1",
        user_message_id="m1",
        prompt="What time is it in Tokyo?",
        conversation_history=[],
    )

    # handle_chat_turn was called with the original prompt
    assert call_log["called"] is True
    assert call_log["kwargs"]["user_message"] == "What time is it in Tokyo?"
    assert call_log["kwargs"]["user_id"] == "u1"

    # TurnResult mirrors what handle_chat_turn returned
    assert result.assistant_content == "hello from bypass"
    # Bypass does NOT add _planner_fallback (that's failure-only)
    assert not (result.metadata or {}).get("_planner_fallback")

    # planner_runs row was created and marked completed with reason=bypassed
    run = get_planner_run("m1")
    assert run is not None
    assert run["status"] == "completed"
    assert '"bypassed"' in (run["metadata_json"] or "")


def test_bypass_thread_id_matches_session_message_format(
    temp_db_with_saver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_user_session_message()
    _stub_handle_chat_turn(monkeypatch)

    planner_module.process_turn(
        user_id="u1", user_email="u1@x.x", granted_scopes=[],
        session_id="s1", user_message_id="m1", prompt="x",
        conversation_history=[],
    )

    run = get_planner_run("m1")
    assert run is not None
    assert run["thread_id"] == "s1:m1"


# ---------------------------------------------------------------------------
# Failure path → silent fallback to simple loop + telemetry tag
# ---------------------------------------------------------------------------


def test_recursion_error_falls_back_to_simple_loop(
    temp_db_with_saver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_user_session_message()
    call_log = _stub_handle_chat_turn(monkeypatch, assistant_content="fallback ok")

    # Make graph.invoke raise RecursionError
    graph = planner_module._get_graph()
    monkeypatch.setattr(graph, "invoke", lambda *a, **kw: (_ for _ in ()).throw(RecursionError("loop")))

    result = planner_module.process_turn(
        user_id="u1", user_email="u1@x.x", granted_scopes=[],
        session_id="s1", user_message_id="m1", prompt="x",
        conversation_history=[],
    )

    assert call_log["called"] is True
    assert result.assistant_content == "fallback ok"
    assert (result.metadata or {}).get("_planner_fallback") is True
    assert (result.metadata or {}).get("_planner_fallback_category") == "planner_recursion_limit"

    run = get_planner_run("m1")
    assert run is not None
    assert run["status"] == "failed"
    assert "planner_recursion_limit" in (run["metadata_json"] or "")


def test_generic_exception_falls_back_to_simple_loop(
    temp_db_with_saver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_user_session_message()
    _stub_handle_chat_turn(monkeypatch, assistant_content="fallback")

    graph = planner_module._get_graph()
    monkeypatch.setattr(graph, "invoke", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom")))

    result = planner_module.process_turn(
        user_id="u1", user_email="u1@x.x", granted_scopes=[],
        session_id="s1", user_message_id="m1", prompt="x",
        conversation_history=[],
    )

    assert (result.metadata or {}).get("_planner_fallback") is True
    assert (result.metadata or {}).get("_planner_fallback_category") == "planner_unexpected"
    run = get_planner_run("m1")
    assert run is not None
    assert run["status"] == "failed"


# ---------------------------------------------------------------------------
# GraphInterrupt is converted into a typed TurnResult (M4.1 change)
# ---------------------------------------------------------------------------


def test_graph_interrupt_converted_to_turn_result_for_clarify(
    temp_db_with_saver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M4.1: process_turn catches GraphInterrupt and returns a TurnResult
    with structural metadata. api/sessions.py and the clarifications
    endpoint route off the metadata flags, not exception types."""
    _seed_user_session_message()
    _stub_handle_chat_turn(monkeypatch)

    graph = planner_module._get_graph()
    clarify_payload = {
        "kind": "single_choice",
        "clarification_id": "clar_abc",
        "question": "Which Priya do you mean?",
        "free_text_allowed": True,
        "options": [
            {
                "id": "priya@example.com",
                "label": "Priya Example",
                "secondary": "priya@example.com",
            }
        ],
    }
    def raise_interrupt(*a, **kw):
        raise GraphInterrupt([{"value": clarify_payload, "resumable": True}])
    monkeypatch.setattr(graph, "invoke", raise_interrupt)

    result = planner_module.process_turn(
        user_id="u1", user_email="u1@x.x", granted_scopes=[],
        session_id="s1", user_message_id="m1", prompt="x",
        conversation_history=[],
    )

    # TurnResult is returned, not raised
    assert "Priya" in result.assistant_content
    metadata = result.metadata or {}
    assert metadata.get("_planner_clarification", {}).get("clarification_id") == "clar_abc"
    assert metadata.get("_planner_run_id") == "m1"

    # planner_runs row is now interrupted_clarify
    run = get_planner_run("m1")
    assert run is not None
    assert run["status"] == "interrupted_clarify"
    assert run["pending_clarification_id"] == "clar_abc"
    stored_meta = json.loads(run["metadata_json"])
    assert stored_meta["pending_clarification"]["options"] == [{
        "id": "priya@example.com",
        "label": "Priya Example",
        "secondary": "priya@example.com",
    }]


# ---------------------------------------------------------------------------
# Pending clarification cancellation when a new turn starts
# ---------------------------------------------------------------------------


def test_new_turn_abandons_pending_interrupted_clarify(
    temp_db_with_saver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_user_session_message()
    # Add a second message for the new turn
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            ("m2", "s1", "user", "second message", now),
        )
        conn.commit()
    finally:
        conn.close()

    # Seed an existing interrupted_clarify run for session s1
    create_planner_run(run_id="m1", user_id="u1", chat_session_id="s1", user_message_id="m1")
    update_status(run_id="m1", next_status="interrupted_clarify",
                  pending_kind="clarify", pending_clarification_id="c1")

    _stub_handle_chat_turn(monkeypatch)

    # New turn — uses m2 as the new user message id
    planner_module.process_turn(
        user_id="u1", user_email="u1@x.x", granted_scopes=[],
        session_id="s1", user_message_id="m2", prompt="never mind, do X",
        conversation_history=[],
    )

    # m1's run is now abandoned
    m1_run = get_planner_run("m1")
    assert m1_run is not None
    assert m1_run["status"] == "abandoned"
    # m2's run completed via bypass
    m2_run = get_planner_run("m2")
    assert m2_run is not None
    assert m2_run["status"] == "completed"


def test_new_turn_does_NOT_abandon_pending_interrupted_confirm(
    temp_db_with_saver: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PHASE-07.14: confirmations are NOT auto-cancelled by a new turn."""
    _seed_user_session_message()
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            ("m2", "s1", "user", "second", now),
        )
        conn.commit()
    finally:
        conn.close()

    create_planner_run(run_id="m1", user_id="u1", chat_session_id="s1", user_message_id="m1")
    update_status(run_id="m1", next_status="interrupted_confirm",
                  pending_kind="confirm", pending_confirmation_id=None)

    _stub_handle_chat_turn(monkeypatch)

    planner_module.process_turn(
        user_id="u1", user_email="u1@x.x", granted_scopes=[],
        session_id="s1", user_message_id="m2", prompt="x",
        conversation_history=[],
    )

    m1_run = get_planner_run("m1")
    assert m1_run is not None
    # interrupted_confirm is preserved — frontend blocks chat anyway
    assert m1_run["status"] == "interrupted_confirm"
