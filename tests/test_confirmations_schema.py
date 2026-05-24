"""Tests for the Phase 7 confirmations schema migration.

M0.5. Verifies:
- metadata_json + planner_confirmation_nonce columns exist after init.
- Sparse partial unique index on planner_confirmation_nonce works:
  * Two rows with the SAME non-null nonce → IntegrityError.
  * Two rows with NULL nonce → both succeed (no collision).
- Existing confirmation INSERTs (without the new columns) still succeed,
  proving the migration is backward-compatible.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path

import pytest

from backend.config.config import get_settings
from backend.persistence.db import connect, initialize_database


@pytest.fixture
def temp_db(monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point Settings.database_path at a fresh on-disk DB for this test."""
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "test_phase7.db"
    # Force a fresh Settings instance and patch the database_path.
    get_settings.cache_clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "database_path", db_path, raising=True)
    initialize_database()
    yield db_path
    get_settings.cache_clear()


def _insert_user_and_session(conn: sqlite3.Connection) -> tuple[str, str]:
    """Create a user + chat_session row so FK constraints pass."""
    from datetime import UTC, datetime
    now = datetime.now(UTC).isoformat()
    conn.execute(
        "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("u1", "sub1", "u1@example.com", "User One", None, now),
    )
    conn.execute(
        "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        ("s1", "u1", "Test session", now, now),
    )
    conn.commit()
    return "u1", "s1"


def _insert_confirmation(
    conn: sqlite3.Connection,
    *,
    cid: str,
    user_id: str,
    session_id: str,
    nonce: str | None = None,
    metadata_json: str | None = None,
) -> None:
    from datetime import UTC, datetime
    now = datetime.now(UTC).isoformat()
    conn.execute(
        """
        INSERT INTO confirmations (
            id, chat_session_id, user_id, argv_json, preview_json,
            risk_class, status, created_at, metadata_json,
            planner_confirmation_nonce
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (cid, session_id, user_id, "[]", "{}", "mutation", "pending", now,
         metadata_json, nonce),
    )
    conn.commit()


def test_new_columns_present_after_init(temp_db: Path) -> None:
    conn = connect()
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(confirmations)")}
        assert "metadata_json" in cols
        assert "planner_confirmation_nonce" in cols
    finally:
        conn.close()


def test_partial_unique_index_exists(temp_db: Path) -> None:
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='confirmations'"
        ).fetchall()
        names = {row["name"] for row in rows}
        assert "idx_confirmations_planner_nonce" in names
        # Verify it's a partial index (has WHERE clause)
        target = next(r for r in rows if r["name"] == "idx_confirmations_planner_nonce")
        assert "WHERE" in target["sql"].upper()
        assert "PLANNER_CONFIRMATION_NONCE IS NOT NULL" in target["sql"].upper()
    finally:
        conn.close()


def test_duplicate_non_null_nonce_raises_integrity_error(temp_db: Path) -> None:
    conn = connect()
    try:
        _insert_user_and_session(conn)
        _insert_confirmation(conn, cid="c1", user_id="u1", session_id="s1", nonce="abc-nonce")
        with pytest.raises(sqlite3.IntegrityError):
            _insert_confirmation(conn, cid="c2", user_id="u1", session_id="s1", nonce="abc-nonce")
    finally:
        conn.close()


def test_multiple_null_nonces_are_allowed(temp_db: Path) -> None:
    """Sparse unique index: NULL is not equal to NULL, so multiple NULLs OK."""
    conn = connect()
    try:
        _insert_user_and_session(conn)
        _insert_confirmation(conn, cid="c1", user_id="u1", session_id="s1", nonce=None)
        _insert_confirmation(conn, cid="c2", user_id="u1", session_id="s1", nonce=None)
        _insert_confirmation(conn, cid="c3", user_id="u1", session_id="s1", nonce=None)
        count = conn.execute("SELECT COUNT(*) FROM confirmations").fetchone()[0]
        assert count == 3
    finally:
        conn.close()


def test_existing_insert_without_new_columns_still_works(temp_db: Path) -> None:
    """The old INSERT shape (no metadata_json, no nonce) must keep working
    so the existing simple-loop confirmation path is unaffected."""
    conn = connect()
    try:
        _insert_user_and_session(conn)
        from datetime import UTC, datetime
        now = datetime.now(UTC).isoformat()
        conn.execute(
            """
            INSERT INTO confirmations (
                id, chat_session_id, user_id, argv_json, preview_json,
                risk_class, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("legacy-1", "s1", "u1", "[]", "{}", "mutation", "pending", now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM confirmations WHERE id = 'legacy-1'").fetchone()
        assert row is not None
        assert row["metadata_json"] is None
        assert row["planner_confirmation_nonce"] is None
    finally:
        conn.close()


def test_initialize_database_is_idempotent(temp_db: Path) -> None:
    """Running initialize_database twice must not error or duplicate the index."""
    initialize_database()
    initialize_database()
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master "
            "WHERE type='index' AND name='idx_confirmations_planner_nonce'"
        ).fetchone()
        assert rows[0] == 1
    finally:
        conn.close()
