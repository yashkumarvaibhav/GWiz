"""CRUD for the planner_runs table.

Phase 7 M0.6. See PHASE_7_PLAN_V3.md §B.1 + DECISIONS_LOG PHASE-07.17.

Status enum is validated on every state transition. Illegal transitions
(e.g. completed → running) raise ValueError. This is the source of
truth for "is there a pending planner run for this session?" — the
LangGraph checkpoint table answers a different question (graph state
snapshots) and is not joined directly from the chat UI.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict

from backend.persistence.db import connect, utc_now


# ---------------------------------------------------------------------------
# Status enum
# ---------------------------------------------------------------------------

PlannerRunStatus = Literal[
    "running",
    "interrupted_clarify",
    "interrupted_confirm",
    "completed",
    "failed",
    "abandoned",
]

_ALL_STATUSES: frozenset[str] = frozenset({
    "running",
    "interrupted_clarify",
    "interrupted_confirm",
    "completed",
    "failed",
    "abandoned",
})

_TERMINAL_STATUSES: frozenset[str] = frozenset({
    "completed",
    "failed",
    "abandoned",
})

# Allowed transitions. Maps current_status -> set of legal next statuses.
# Terminal statuses are sinks (no outbound transitions).
_LEGAL_TRANSITIONS: dict[str, frozenset[str]] = {
    "running": frozenset({
        "interrupted_clarify",
        "interrupted_confirm",
        "completed",
        "failed",
        "abandoned",
    }),
    "interrupted_clarify": frozenset({
        "running",
        "completed",
        "failed",
        "abandoned",
    }),
    "interrupted_confirm": frozenset({
        "running",
        "completed",
        "failed",
        "abandoned",
    }),
    "completed": frozenset(),
    "failed": frozenset(),
    "abandoned": frozenset(),
}


def _validate_status(status: str) -> None:
    if status not in _ALL_STATUSES:
        raise ValueError(
            f"Invalid planner_run status {status!r}; expected one of {sorted(_ALL_STATUSES)}"
        )


def _validate_transition(current: str, next_status: str) -> None:
    _validate_status(next_status)
    allowed = _LEGAL_TRANSITIONS.get(current, frozenset())
    if next_status not in allowed:
        raise ValueError(
            f"Illegal planner_run status transition {current!r} -> {next_status!r}; "
            f"allowed from {current!r}: {sorted(allowed)}"
        )


# ---------------------------------------------------------------------------
# Public row shape
# ---------------------------------------------------------------------------

class PlannerRun(TypedDict, total=False):
    id: str
    user_id: str
    chat_session_id: str
    user_message_id: str
    thread_id: str
    status: PlannerRunStatus
    pending_kind: str | None
    pending_confirmation_id: str | None
    pending_clarification_id: str | None
    created_at: str
    updated_at: str
    completed_at: str | None
    metadata_json: str | None


def _row_to_run(row: Any) -> PlannerRun:
    return PlannerRun(
        id=row["id"],
        user_id=row["user_id"],
        chat_session_id=row["chat_session_id"],
        user_message_id=row["user_message_id"],
        thread_id=row["thread_id"],
        status=row["status"],
        pending_kind=row["pending_kind"],
        pending_confirmation_id=row["pending_confirmation_id"],
        pending_clarification_id=row["pending_clarification_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        completed_at=row["completed_at"],
        metadata_json=row["metadata_json"],
    )


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

def create_planner_run(
    *,
    run_id: str,
    user_id: str,
    chat_session_id: str,
    user_message_id: str,
    thread_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> PlannerRun:
    """Create a new planner_run row with status='running'.

    Args:
        run_id: typically equal to user_message_id (PHASE-07.17).
        thread_id: defaults to f"{chat_session_id}:{user_message_id}"
                   per PHASE-07.15. Override only for tests.
    """
    derived_thread_id = thread_id or f"{chat_session_id}:{user_message_id}"
    now = utc_now()
    metadata_json = json.dumps(metadata, ensure_ascii=False) if metadata else None

    with connect() as connection:
        connection.execute(
            """
            INSERT INTO planner_runs (
                id, user_id, chat_session_id, user_message_id, thread_id,
                status, pending_kind, pending_confirmation_id, pending_clarification_id,
                created_at, updated_at, completed_at, metadata_json
            )
            VALUES (?, ?, ?, ?, ?, 'running', NULL, NULL, NULL, ?, ?, NULL, ?)
            """,
            (
                run_id, user_id, chat_session_id, user_message_id, derived_thread_id,
                now, now, metadata_json,
            ),
        )
        connection.commit()
    fetched = get_planner_run(run_id)
    assert fetched is not None  # we just inserted
    return fetched


def get_planner_run(run_id: str) -> PlannerRun | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM planner_runs WHERE id = ?", (run_id,)
        ).fetchone()
    return _row_to_run(row) if row is not None else None


def update_status(
    *,
    run_id: str,
    next_status: PlannerRunStatus,
    pending_kind: str | None = None,
    pending_confirmation_id: str | None = None,
    pending_clarification_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> PlannerRun:
    """Atomically transition status with validation.

    Caller passes pending_kind/pending_confirmation_id/pending_clarification_id
    when transitioning to interrupted_* or back to running. Pass None to
    clear them (e.g., when transitioning to completed/failed/abandoned).

    Raises ValueError on illegal status transition. The underlying SQL
    UPDATE is conditional on the current status to prevent races.
    """
    current = get_planner_run(run_id)
    if current is None:
        raise LookupError(f"planner_run {run_id} not found")
    _validate_transition(current["status"], next_status)

    now = utc_now()
    completed_at = now if next_status in _TERMINAL_STATUSES else None
    metadata_json = json.dumps(metadata, ensure_ascii=False) if metadata else current.get("metadata_json")

    with connect() as connection:
        cursor = connection.execute(
            """
            UPDATE planner_runs
               SET status = ?,
                   pending_kind = ?,
                   pending_confirmation_id = ?,
                   pending_clarification_id = ?,
                   updated_at = ?,
                   completed_at = ?,
                   metadata_json = ?
             WHERE id = ?
               AND status = ?
            """,
            (
                next_status,
                pending_kind,
                pending_confirmation_id,
                pending_clarification_id,
                now,
                completed_at,
                metadata_json,
                run_id,
                current["status"],
            ),
        )
        if cursor.rowcount == 0:
            # Concurrent update raced us; surface as a clear error rather
            # than silently no-op'ing.
            raise RuntimeError(
                f"planner_run {run_id} status changed concurrently; "
                f"expected {current['status']!r} when applying {next_status!r}"
            )
        connection.commit()

    fetched = get_planner_run(run_id)
    assert fetched is not None
    return fetched


def list_runs_for_session(
    chat_session_id: str,
    *,
    status: PlannerRunStatus | None = None,
) -> list[PlannerRun]:
    """List planner runs for a session, most-recently-updated first."""
    with connect() as connection:
        if status is None:
            rows = connection.execute(
                """
                SELECT * FROM planner_runs
                 WHERE chat_session_id = ?
              ORDER BY updated_at DESC
                """,
                (chat_session_id,),
            ).fetchall()
        else:
            _validate_status(status)
            rows = connection.execute(
                """
                SELECT * FROM planner_runs
                 WHERE chat_session_id = ?
                   AND status = ?
              ORDER BY updated_at DESC
                """,
                (chat_session_id, status),
            ).fetchall()
    return [_row_to_run(r) for r in rows]


def list_pending_runs(chat_session_id: str) -> list[PlannerRun]:
    """Return runs awaiting user input (clarify OR confirm)."""
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT * FROM planner_runs
             WHERE chat_session_id = ?
               AND status IN ('interrupted_clarify', 'interrupted_confirm')
          ORDER BY updated_at DESC
            """,
            (chat_session_id,),
        ).fetchall()
    return [_row_to_run(r) for r in rows]


def get_run_by_thread(thread_id: str) -> PlannerRun | None:
    """Reverse lookup: from LangGraph thread_id to the app-level run."""
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM planner_runs WHERE thread_id = ?", (thread_id,)
        ).fetchone()
    return _row_to_run(row) if row is not None else None
