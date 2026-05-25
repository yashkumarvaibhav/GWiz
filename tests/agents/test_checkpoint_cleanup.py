"""Fix-6 test: abandoning a clarification must also drop its LangGraph
checkpoint state.

Codex #6. Before fix, _cancel_pending_clarifications_for_session marked
the planner_run abandoned but left the SqliteSaver checkpoint rows
behind — they accumulated forever and the saved interrupt state never
went away.
"""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path
from contextlib import contextmanager

import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import END, MessagesState, START, StateGraph
from langgraph.types import interrupt

import backend.agents.planner as planner_module
from backend.agents.saver import (
    _reset_for_tests,
    get_checkpointer,
    saver_lock,
    setup_saver,
)
from backend.config.config import get_settings
from backend.persistence.db import connect, initialize_database
from backend.persistence.planner_runs import create_planner_run, update_status


@pytest.fixture
def temp_db_and_saver(monkeypatch: pytest.MonkeyPatch):
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "fix6.db"
    get_settings.cache_clear()
    s = get_settings()
    monkeypatch.setattr(s, "database_path", db_path, raising=True)
    initialize_database()
    _reset_for_tests()
    setup_saver()
    planner_module._reset_for_tests()
    yield s
    planner_module._reset_for_tests()
    _reset_for_tests()
    get_settings.cache_clear()


def _seed_session_with_pending_clarify(thread_id: str) -> None:
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("u6", "sub_u6", "u6@x.x", "U", None, now),
        )
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("s6", "u6", "T", now, now),
        )
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            ("m6", "s6", "user", "x", now),
        )
        conn.commit()
    finally:
        conn.close()

    # Create the planner_runs row, mark it interrupted_clarify
    create_planner_run(
        run_id="m6", user_id="u6",
        chat_session_id="s6", user_message_id="m6",
        thread_id=thread_id,
    )
    update_status(
        run_id="m6",
        next_status="interrupted_clarify",
        pending_kind="clarify",
        pending_clarification_id="clar_test",
    )

    # Run a tiny graph that actually interrupts → saves a checkpoint to the
    # shared SqliteSaver with this thread_id
    def ask_node(state: MessagesState) -> dict:
        interrupt({"question": "test"})
        return {"messages": [AIMessage(content="never")]}

    builder = StateGraph(MessagesState)
    builder.add_node("ask", ask_node)
    builder.add_edge(START, "ask")
    builder.add_edge("ask", END)
    graph = builder.compile(checkpointer=get_checkpointer())
    config = {"configurable": {"thread_id": thread_id}}
    with saver_lock():
        graph.invoke({"messages": []}, config=config)


def _checkpoint_count(thread_id: str) -> int:
    """Count checkpoint rows for this thread_id in the shared DB."""
    conn = connect()
    try:
        n = conn.execute(
            "SELECT COUNT(*) FROM checkpoints WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()[0]
    finally:
        conn.close()
    return n


def test_abandon_drops_checkpoint_rows(temp_db_and_saver) -> None:
    thread_id = "s6:m6"
    _seed_session_with_pending_clarify(thread_id)
    # Pre-fix would leave checkpoint rows after abandon. Confirm rows
    # exist before our cleanup fires:
    assert _checkpoint_count(thread_id) > 0, (
        "test setup didn't create a checkpoint — fix the test, not the code"
    )

    # Trigger abandon via the cleanup helper. Codex #6 says this MUST
    # remove the checkpoint rows.
    planner_module._cancel_pending_clarifications_for_session("s6")

    assert _checkpoint_count(thread_id) == 0, (
        "abandon left checkpoint rows behind (Codex #6)"
    )


def test_abandon_handles_missing_saver_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    """If the saver isn't initialized (test path that didn't call
    setup_saver), _drop_checkpoint_for_thread must no-op silently
    rather than raise."""
    from backend.agents.saver import _reset_for_tests
    _reset_for_tests()  # leave saver uninitialized
    planner_module._reset_for_tests()
    # Should not raise
    planner_module._drop_checkpoint_for_thread("nonexistent_thread")


def test_drop_checkpoint_fallback_deletes_writes_table(
    temp_db_and_saver,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If saver.delete_thread fails, the fallback must delete LangGraph's
    current sqlite tables. This version uses ``writes``, not the older
    ``checkpoint_writes`` name.
    """
    thread_id = "fallback-thread"
    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO checkpoints (
                thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id,
                type, checkpoint, metadata
            ) VALUES (?, '', 'cp1', NULL, 'msgpack', X'', X'')
            """,
            (thread_id,),
        )
        conn.execute(
            """
            INSERT INTO writes (
                thread_id, checkpoint_ns, checkpoint_id, task_id, idx,
                channel, type, value
            ) VALUES (?, '', 'cp1', 'task1', 0, 'state', 'msgpack', X'')
            """,
            (thread_id,),
        )
        conn.commit()
    finally:
        conn.close()

    class _FailingSaver:
        def delete_thread(self, _thread_id: str) -> None:
            raise RuntimeError("force fallback")

    @contextmanager
    def _lock():
        yield

    monkeypatch.setattr(planner_module, "get_checkpointer", lambda: _FailingSaver())
    monkeypatch.setattr(planner_module, "saver_lock", _lock)

    planner_module._drop_checkpoint_for_thread(thread_id)

    conn = connect()
    try:
        checkpoint_count = conn.execute(
            "SELECT COUNT(*) FROM checkpoints WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()[0]
        writes_count = conn.execute(
            "SELECT COUNT(*) FROM writes WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()[0]
    finally:
        conn.close()
    assert checkpoint_count == 0
    assert writes_count == 0
