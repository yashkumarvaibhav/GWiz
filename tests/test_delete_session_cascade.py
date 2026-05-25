"""Fix-3 test: delete_chat_session must succeed even when the session
has planner_runs rows that FK to its messages.

Codex blocker #3. Before fix: FK constraint failed because planner_runs
held a UNIQUE NOT NULL reference to messages(id) and delete_chat_session
deleted messages before planner_runs.
"""

from __future__ import annotations

import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backend.config.config import get_settings
from backend.persistence.db import (
    connect,
    delete_chat_session,
    initialize_database,
)
from backend.persistence.planner_runs import create_planner_run, get_planner_run


@pytest.fixture
def temp_db(monkeypatch: pytest.MonkeyPatch) -> Path:
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "fix3.db"
    get_settings.cache_clear()
    s = get_settings()
    monkeypatch.setattr(s, "database_path", db_path, raising=True)
    initialize_database()
    yield db_path
    get_settings.cache_clear()


def _seed_session_with_message(
    user_id: str = "u3", session_id: str = "s3", message_id: str = "m3"
) -> None:
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, f"sub_{user_id}", f"{user_id}@x.x", user_id, None, now),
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


def test_delete_chat_session_with_planner_runs_succeeds(temp_db: Path) -> None:
    """Reproduces Codex's failing scenario: session has a planner_run
    referencing a message via FK; delete_chat_session must succeed,
    not raise IntegrityError."""
    _seed_session_with_message()
    create_planner_run(
        run_id="m3", user_id="u3",
        chat_session_id="s3", user_message_id="m3",
    )
    assert get_planner_run("m3") is not None

    # Before the fix this raised sqlite3.IntegrityError
    assert delete_chat_session("u3", "s3") is True

    # All dependent rows are gone
    assert get_planner_run("m3") is None
    conn = connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM chat_sessions WHERE id='s3'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM messages WHERE chat_session_id='s3'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM planner_runs WHERE chat_session_id='s3'").fetchone()[0] == 0
    finally:
        conn.close()


def test_delete_chat_session_without_planner_runs_still_works(temp_db: Path) -> None:
    """Regression guard: the simple-loop (no planner_runs) path must
    keep working unchanged."""
    _seed_session_with_message()
    assert delete_chat_session("u3", "s3") is True
    conn = connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM chat_sessions WHERE id='s3'").fetchone()[0] == 0
    finally:
        conn.close()


def test_delete_unknown_session_returns_false(temp_db: Path) -> None:
    _seed_session_with_message()
    assert delete_chat_session("u3", "nope") is False


def test_delete_only_affects_target_user(temp_db: Path) -> None:
    """User A's deletion attempt on User B's session is a no-op."""
    _seed_session_with_message("user_a", "sess_a", "msg_a")
    _seed_session_with_message("user_b", "sess_b", "msg_b")
    create_planner_run(
        run_id="msg_b", user_id="user_b",
        chat_session_id="sess_b", user_message_id="msg_b",
    )
    # User A tries to delete user B's session — must fail cleanly
    assert delete_chat_session("user_a", "sess_b") is False
    # User B's data still intact
    assert get_planner_run("msg_b") is not None
