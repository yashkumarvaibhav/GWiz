"""Tests for backend/agents/saver.py.

Phase 7 M2.1. Verifies:
- setup_saver() is idempotent (call twice → same instance).
- get_checkpointer() raises clearly when setup hasn't run.
- The saver writes checkpoint tables into the existing workspace-chat.db.
- A graph invoke under saver_lock + thread_id round-trips state.
- teardown_saver() releases the connection cleanly.
- PRAGMA journal_mode is WAL on the saver's connection.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import END, MessagesState, START, StateGraph

from backend.agents import saver as saver_module
from backend.agents.saver import (
    _reset_for_tests,
    get_checkpointer,
    saver_lock,
    setup_saver,
    teardown_saver,
)
from backend.config.config import get_settings


@pytest.fixture
def temp_db(tmp_path: Path):
    """Let the saver create its own tables in a new database."""
    db_path = tmp_path / "saver_test.db"
    _reset_for_tests()
    try:
        with pytest.MonkeyPatch.context() as env:
            env.setenv("DATABASE_PATH", str(db_path))
            get_settings.cache_clear()
            yield db_path
    finally:
        _reset_for_tests()
        get_settings.cache_clear()


def test_get_checkpointer_before_setup_raises(temp_db: Path) -> None:
    with pytest.raises(RuntimeError, match="not initialized"):
        get_checkpointer()


def test_setup_saver_is_idempotent(temp_db: Path) -> None:
    first = setup_saver()
    second = setup_saver()
    assert first is second


def test_saver_creates_checkpoint_tables_in_shared_db(temp_db: Path) -> None:
    setup_saver()
    # Open the same DB from a fresh connection and look for the tables.
    conn = sqlite3.connect(str(temp_db))
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        names = {r[0] for r in rows}
        assert "checkpoints" in names, f"expected checkpoints table; found {sorted(names)}"
    finally:
        conn.close()


def test_pragma_journal_mode_is_wal(temp_db: Path) -> None:
    setup_saver()
    # Module-private but stable for tests.
    conn = saver_module._conn
    assert conn is not None
    row = conn.execute("PRAGMA journal_mode").fetchone()
    assert row[0].lower() == "wal"


def test_pragma_busy_timeout_is_set(temp_db: Path) -> None:
    setup_saver()
    conn = saver_module._conn
    assert conn is not None
    row = conn.execute("PRAGMA busy_timeout").fetchone()
    assert row[0] == 5000


def test_graph_round_trip_through_shared_saver(temp_db: Path) -> None:
    """Full smoke: build a graph, invoke under saver_lock, verify checkpoint."""
    setup_saver()
    saver = get_checkpointer()

    def reply(state: MessagesState) -> dict:
        return {"messages": [AIMessage(content="from-saver")]}

    builder = StateGraph(MessagesState)
    builder.add_node("reply", reply)
    builder.add_edge(START, "reply")
    builder.add_edge("reply", END)
    graph = builder.compile(checkpointer=saver)

    config = {"configurable": {"thread_id": "smoke-thread"}}
    with saver_lock():
        result = graph.invoke({"messages": []}, config=config)
    assert result["messages"][-1].content == "from-saver"

    # Verify checkpoint was persisted: fetch via tuple lookup.
    snapshot = saver.get_tuple(config)
    assert snapshot is not None


def test_teardown_saver_releases_connection(temp_db: Path) -> None:
    setup_saver()
    assert saver_module._conn is not None
    teardown_saver()
    assert saver_module._conn is None
    assert saver_module._saver is None
    # Calling teardown again must not raise.
    teardown_saver()


def test_saver_lock_is_a_context_manager(temp_db: Path) -> None:
    """Confirms the public lock helper actually acquires/releases.

    Acquiring twice would deadlock if it were the same plain Lock object
    in a single thread (Lock is not re-entrant). This test would block
    forever (and pytest would time out) if that contract regressed.
    """
    setup_saver()
    with saver_lock():
        pass  # acquired + released
    with saver_lock():
        pass  # can acquire again after release


def test_setup_creates_db_parent_dirs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Setup must create missing parent directories for the DB path."""
    db_path = tmp_path / "nested" / "deeper" / "saver.db"
    assert not db_path.parent.exists()
    get_settings.cache_clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "database_path", db_path, raising=True)
    _reset_for_tests()
    try:
        setup_saver()
        assert db_path.parent.exists()
        assert db_path.exists()
    finally:
        _reset_for_tests()
        get_settings.cache_clear()
