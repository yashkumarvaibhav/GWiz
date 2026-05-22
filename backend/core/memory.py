"""Adapter for partner's SharedMemoryStore against our DB-backed memory.

Our memory is per-user with key+value scoped under a user_id (see
`backend/persistence/db.py` and `backend/api/memory.py`). Partner's
`SharedMemoryStore` was a single-process global with `put()` and
`list_all()` methods.

For partner-ported flows (AgentController) that don't yet carry a real
authenticated user_id, we route writes to a synthetic AGENT_DEFAULT_USER.
The synthetic user is created lazily on first write so the FOREIGN KEY
constraint on `memory.user_id → users.id` is satisfied.

A future enhancement can replace this with the actual signed-in user.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Any

from backend.persistence.db import connect, list_memory_entries, upsert_memory_entry


AGENT_DEFAULT_USER = "agent-default"
AGENT_DEFAULT_EMAIL = "agent@workspace-chat.local"


def _ensure_synthetic_user() -> None:
    """Create the synthetic AGENT_DEFAULT_USER row if it doesn't already exist."""
    connection = connect()
    try:
        existing = connection.execute(
            "SELECT id FROM users WHERE id = ?", (AGENT_DEFAULT_USER,)
        ).fetchone()
        if existing is not None:
            return
        connection.execute(
            """
            INSERT INTO users (id, google_sub, email, name, picture_url, created_at)
            VALUES (?, ?, ?, ?, NULL, ?)
            """,
            (
                AGENT_DEFAULT_USER,
                AGENT_DEFAULT_USER,  # google_sub must be unique; reuse the id
                AGENT_DEFAULT_EMAIL,
                "Workspace Agent (synthetic)",
                datetime.now(UTC).isoformat(),
            ),
        )
        connection.commit()
    finally:
        connection.close()


class SharedMemoryStore:
    """Adapter exposing partner's API on top of our per-user DB store."""

    def __init__(self, db_path: str | None = None) -> None:
        # db_path arg preserved for API compatibility; we always use the
        # shared backend DB initialised by initialize_database().
        self._user_id = AGENT_DEFAULT_USER

    def put(self, key: str, value: dict[str, Any] | str) -> None:
        # Partner's value was a dict; our store accepts strings, so coerce.
        if isinstance(value, dict):
            payload = str(value)
        else:
            payload = str(value)
        try:
            upsert_memory_entry(user_id=self._user_id, key=key, value=payload, pinned=False, source="llm")
        except sqlite3.IntegrityError:
            _ensure_synthetic_user()
            upsert_memory_entry(user_id=self._user_id, key=key, value=payload, pinned=False, source="llm")

    def list_all(self) -> list[dict[str, Any]]:
        entries = list_memory_entries(self._user_id)
        return [
            {"key": entry["key"], "value": entry["value"], "updated_at": entry.get("updated_at", "")}
            for entry in entries
        ]
