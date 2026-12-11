"""CRUD for the Actions tab (feat/actions-tab): action_items + action_scans.

One `action_items` row = one distinct obligation ("ask") the user must act on,
keyed by a kind-independent content fingerprint
(`source_key = thread_id:anchor_message_id:fingerprint`) so two asks in one
thread/message are tracked independently. `kind` is a mutable attribute, never
part of the key, so a reclassification across scans updates the same row.

`action_scans` holds a per-(user, source) scan watermark + an atomic lease so a
crashed scan self-recovers and the watermark never advances past unprocessed
mail. Execution is **at-most-once**: an atomic `idle/failed → executing` CAS plus
a lease guards against double-sends; reconciliation (a later phase) recovers the
true outcome of an ambiguous send via the persisted `outgoing_message_id`.

See the actions plan §2-§5. Conventions mirror persistence/planner_runs.py.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, TypedDict

from backend.persistence.db import connect, utc_now
from backend.persistence.ids import new_ulid

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

ActionKind = Literal["announcement", "reply_needed", "action_needed", "bulk_digest"]
ActionStatus = Literal["pending", "completed"]
CompletionReason = Literal["read", "tackled", "sent", "dismissed"]
ExecStatus = Literal["idle", "executing", "sent", "failed", "unknown"]
ScanStatus = Literal["idle", "running", "error"]

# Default lease windows (seconds).
SCAN_LEASE_SECONDS = 600  # 10 min — a scan that outlives this is presumed dead
EXEC_LEASE_SECONDS = 120  # 2 min — an executing send past this is ambiguous


# ---------------------------------------------------------------------------
# Row shapes
# ---------------------------------------------------------------------------

class ActionItem(TypedDict, total=False):
    id: str
    user_id: str
    source: str
    source_key: str
    thread_id: str | None
    anchor_message_id: str | None
    fingerprint: str | None
    kind: ActionKind
    status: ActionStatus
    completion_reason: CompletionReason | None
    title: str
    summary: str | None
    urgency: str | None
    context_json: str | None
    ai_draft: str | None
    draft_json: str | None
    chat_json: str | None
    exec_status: ExecStatus
    idempotency_key: str | None
    exec_lease_expires_at: str | None
    outgoing_message_id: str | None
    sent_message_id: str | None
    exec_error: str | None
    executed_at: str | None
    source_last_ts: str | None
    created_at: str
    updated_at: str
    completed_at: str | None


class ActionScan(TypedDict, total=False):
    user_id: str
    source: str
    processed_through: str | None
    status: ScanStatus
    lease_expires_at: str | None
    started_at: str | None
    finished_at: str | None
    last_error: str | None
    found_count: int


def _row_to_item(row: Any) -> ActionItem:
    return ActionItem(
        id=row["id"],
        user_id=row["user_id"],
        source=row["source"],
        source_key=row["source_key"],
        thread_id=row["thread_id"],
        anchor_message_id=row["anchor_message_id"],
        fingerprint=row["fingerprint"],
        kind=row["kind"],
        status=row["status"],
        completion_reason=row["completion_reason"],
        title=row["title"],
        summary=row["summary"],
        urgency=row["urgency"],
        context_json=row["context_json"],
        ai_draft=row["ai_draft"],
        draft_json=row["draft_json"],
        chat_json=row["chat_json"],
        exec_status=row["exec_status"],
        idempotency_key=row["idempotency_key"],
        exec_lease_expires_at=row["exec_lease_expires_at"],
        outgoing_message_id=row["outgoing_message_id"],
        sent_message_id=row["sent_message_id"],
        exec_error=row["exec_error"],
        executed_at=row["executed_at"],
        source_last_ts=row["source_last_ts"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        completed_at=row["completed_at"],
    )


def _row_to_scan(row: Any) -> ActionScan:
    return ActionScan(
        user_id=row["user_id"],
        source=row["source"],
        processed_through=row["processed_through"],
        status=row["status"],
        lease_expires_at=row["lease_expires_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        last_error=row["last_error"],
        found_count=row["found_count"],
    )


def _dumps(value: dict[str, Any] | list[Any] | None) -> str | None:
    return json.dumps(value, ensure_ascii=False) if value is not None else None


# ---------------------------------------------------------------------------
# action_items — reads
# ---------------------------------------------------------------------------

def get_action_item(item_id: str) -> ActionItem | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM action_items WHERE id = ?", (item_id,)
        ).fetchone()
    return _row_to_item(row) if row is not None else None


def get_action_item_for_user(item_id: str, user_id: str) -> ActionItem | None:
    """Ownership-scoped fetch — endpoints use this so one user can't touch
    another's items even with a guessed id."""
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM action_items WHERE id = ? AND user_id = ?",
            (item_id, user_id),
        ).fetchone()
    return _row_to_item(row) if row is not None else None


def get_by_key(user_id: str, source: str, source_key: str) -> ActionItem | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM action_items WHERE user_id = ? AND source = ? AND source_key = ?",
            (user_id, source, source_key),
        ).fetchone()
    return _row_to_item(row) if row is not None else None


def list_action_items(
    user_id: str,
    *,
    source: str | None = None,
    status: ActionStatus | None = None,
) -> list[ActionItem]:
    """List a user's items. Pending first, then by urgency (high→low) and most
    recent. Completed items sort most-recently-completed first."""
    clauses = ["user_id = ?"]
    params: list[Any] = [user_id]
    if source is not None:
        clauses.append("source = ?")
        params.append(source)
    if status is not None:
        clauses.append("status = ?")
        params.append(status)
    where = " AND ".join(clauses)
    order = (
        " ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END,"
        " CASE WHEN status = 'pending' THEN"
        " CASE urgency WHEN 'high' THEN 0 WHEN 'normal' THEN 1 WHEN 'low' THEN 2 ELSE 3 END"
        " ELSE 0 END,"
        " COALESCE(completed_at, updated_at) DESC"
    )
    with connect() as connection:
        rows = connection.execute(
            f"SELECT * FROM action_items WHERE {where}{order}",  # noqa: S608  Fixed WHERE/ORDER clauses. Values are bound.
            params,
        ).fetchall()
    return [_row_to_item(r) for r in rows]


def list_items_for_thread(user_id: str, source: str, thread_id: str) -> list[ActionItem]:
    """All items (pending + completed) on a thread, most-actionable first — backs
    the Gmail reader's action bar."""
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT * FROM action_items
             WHERE user_id = ? AND source = ? AND thread_id = ?
          ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END,
                   CASE kind WHEN 'reply_needed' THEN 0 WHEN 'action_needed' THEN 1
                             WHEN 'announcement' THEN 2 ELSE 3 END,
                   updated_at DESC
            """,
            (user_id, source, thread_id),
        ).fetchall()
    return [_row_to_item(r) for r in rows]


def list_open_obligations_for_thread(
    user_id: str, source: str, thread_id: str
) -> list[ActionItem]:
    """Pending obligations on a thread — fed to the classifier so it can reuse
    an existing fingerprint instead of minting a duplicate (obligation-aware)."""
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT * FROM action_items
             WHERE user_id = ? AND source = ? AND thread_id = ? AND status = 'pending'
            """,
            (user_id, source, thread_id),
        ).fetchall()
    return [_row_to_item(r) for r in rows]


# ---------------------------------------------------------------------------
# action_items — writes
# ---------------------------------------------------------------------------

def upsert_obligation(
    *,
    user_id: str,
    source: str,
    source_key: str,
    thread_id: str | None,
    anchor_message_id: str | None,
    fingerprint: str | None,
    kind: ActionKind,
    title: str,
    summary: str | None,
    urgency: str | None,
    context: dict[str, Any] | None,
    ai_draft: str | None,
    default_draft: dict[str, Any] | None,
    source_last_ts: str | None,
) -> ActionItem:
    """Insert a newly-seen open obligation, or refresh an existing pending one.

    Preserve semantics (plan §2):
      * new                 → INSERT as 'pending'.
      * existing 'pending'  → refresh kind/title/summary/urgency/context/last_ts;
                              refresh ai_draft always (it's the latest suggestion);
                              set draft_json only when it's still NULL so a user's
                              edited draft is never clobbered.
      * existing 'completed'→ leave untouched (reopen is an explicit call; a *new*
                              ask is a different fingerprint = a different row).

    This never auto-completes — resolution is decided by the scanner/user and
    applied via mark_completed()/reopen_action_item().
    """
    now = utc_now()
    context_json = _dumps(context)
    default_draft_json = _dumps(default_draft)

    with connect() as connection:
        existing = connection.execute(
            "SELECT id, status, draft_json FROM action_items"
            " WHERE user_id = ? AND source = ? AND source_key = ?",
            (user_id, source, source_key),
        ).fetchone()

        if existing is None:
            item_id = new_ulid("act")
            connection.execute(
                """
                INSERT INTO action_items (
                    id, user_id, source, source_key, thread_id, anchor_message_id,
                    fingerprint, kind, status, completion_reason, title, summary,
                    urgency, context_json, ai_draft, draft_json, chat_json,
                    exec_status, source_last_ts, created_at, updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?, ?, ?, ?, ?, NULL,
                          'idle', ?, ?, ?, NULL)
                """,
                (
                    item_id, user_id, source, source_key, thread_id, anchor_message_id,
                    fingerprint, kind, title, summary, urgency, context_json,
                    ai_draft, default_draft_json, source_last_ts, now, now,
                ),
            )
        elif existing["status"] == "pending":
            connection.execute(
                """
                UPDATE action_items
                   SET kind = ?, title = ?, summary = ?, urgency = ?,
                       context_json = ?, ai_draft = ?, source_last_ts = ?, updated_at = ?,
                       draft_json = CASE WHEN draft_json IS NULL THEN ? ELSE draft_json END
                 WHERE id = ?
                """,
                (
                    kind, title, summary, urgency, context_json, ai_draft,
                    source_last_ts, now, default_draft_json, existing["id"],
                ),
            )
        # else: completed — intentionally left untouched.
        connection.commit()

    item = get_by_key(user_id, source, source_key)
    assert item is not None  # we just inserted or it already existed
    return item


def mark_completed(
    item_id: str, *, reason: CompletionReason
) -> ActionItem | None:
    now = utc_now()
    with connect() as connection:
        connection.execute(
            """
            UPDATE action_items
               SET status = 'completed', completion_reason = ?, completed_at = ?, updated_at = ?
             WHERE id = ?
            """,
            (reason, now, now, item_id),
        )
        connection.commit()
    return get_action_item(item_id)


def reopen_action_item(item_id: str) -> ActionItem | None:
    """Re-open a completed item when a genuinely new inbound ask arrives."""
    now = utc_now()
    with connect() as connection:
        connection.execute(
            """
            UPDATE action_items
               SET status = 'pending', completion_reason = NULL, completed_at = NULL, updated_at = ?
             WHERE id = ?
            """,
            (now, item_id),
        )
        connection.commit()
    return get_action_item(item_id)


def save_draft(item_id: str, *, draft: dict[str, Any]) -> ActionItem | None:
    """Persist user edits to the structured reply draft (To/Cc/body…)."""
    now = utc_now()
    with connect() as connection:
        connection.execute(
            "UPDATE action_items SET draft_json = ?, updated_at = ? WHERE id = ?",
            (_dumps(draft), now, item_id),
        )
        connection.commit()
    return get_action_item(item_id)


def set_refined_draft(
    item_id: str, *, ai_draft: str | None, draft: dict[str, Any] | None
) -> ActionItem | None:
    """Store an LLM-refined draft (refine endpoint). Updates both the AI
    suggestion and the editable draft."""
    now = utc_now()
    with connect() as connection:
        connection.execute(
            "UPDATE action_items SET ai_draft = ?, draft_json = ?, updated_at = ? WHERE id = ?",
            (ai_draft, _dumps(draft), now, item_id),
        )
        connection.commit()
    return get_action_item(item_id)


def append_chat(item_id: str, *, role: str, content: str) -> ActionItem | None:
    """Append a turn to the per-item refine transcript."""
    now = utc_now()
    with connect() as connection:
        row = connection.execute(
            "SELECT chat_json FROM action_items WHERE id = ?", (item_id,)
        ).fetchone()
        if row is None:
            return None
        transcript: list[dict[str, Any]] = json.loads(row["chat_json"]) if row["chat_json"] else []
        transcript.append({"role": role, "content": content, "ts": now})
        connection.execute(
            "UPDATE action_items SET chat_json = ?, updated_at = ? WHERE id = ?",
            (_dumps(transcript), now, item_id),
        )
        connection.commit()
    return get_action_item(item_id)


# ---------------------------------------------------------------------------
# At-most-once execution (CAS + lease)
# ---------------------------------------------------------------------------

def begin_execute(
    item_id: str,
    *,
    idempotency_key: str,
    outgoing_message_id: str,
    lease_seconds: int = EXEC_LEASE_SECONDS,
) -> ActionItem | None:
    """Atomically claim a send: `idle|failed → executing`. Returns the row iff
    this caller won the transition; None if the item is already
    executing/sent/unknown (the caller should then return the existing result
    rather than resend)."""
    now_dt = datetime.now(UTC)
    now = now_dt.isoformat()
    expiry = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
    with connect() as connection:
        cursor = connection.execute(
            """
            UPDATE action_items
               SET exec_status = 'executing', idempotency_key = ?, outgoing_message_id = ?,
                   exec_lease_expires_at = ?, exec_error = NULL, updated_at = ?
             WHERE id = ? AND status = 'pending' AND exec_status IN ('idle', 'failed')
            """,
            (idempotency_key, outgoing_message_id, expiry, now, item_id),
        )
        connection.commit()
        if cursor.rowcount == 0:
            return None
    return get_action_item(item_id)


def finish_execute(
    item_id: str,
    *,
    exec_status: Literal["sent", "failed", "unknown"],
    sent_message_id: str | None = None,
    exec_error: str | None = None,
) -> ActionItem | None:
    """Resolve a claimed send. On 'sent' the obligation is completed
    (reason='sent'); 'failed' is safe to retry; 'unknown' must be reconciled,
    never auto-resent."""
    now = utc_now()
    with connect() as connection:
        if exec_status == "sent":
            connection.execute(
                """
                UPDATE action_items
                   SET exec_status = 'sent', sent_message_id = ?, exec_error = NULL,
                       executed_at = ?, exec_lease_expires_at = NULL,
                       status = 'completed', completion_reason = 'sent', completed_at = ?, updated_at = ?
                 WHERE id = ?
                """,
                (sent_message_id, now, now, now, item_id),
            )
        else:
            connection.execute(
                """
                UPDATE action_items
                   SET exec_status = ?, exec_error = ?, executed_at = ?, exec_lease_expires_at = NULL, updated_at = ?
                 WHERE id = ?
                """,
                (exec_status, exec_error, now, now, item_id),
            )
        connection.commit()
    return get_action_item(item_id)


def list_stale_executing(*, now: str | None = None) -> list[ActionItem]:
    """Executing rows whose lease has expired — a crashed/ambiguous send. The
    reconciler marks these 'unknown' and checks SENT before any manual retry."""
    cutoff = now or utc_now()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT * FROM action_items
             WHERE exec_status = 'executing'
               AND exec_lease_expires_at IS NOT NULL
               AND exec_lease_expires_at < ?
            """,
            (cutoff,),
        ).fetchall()
    return [_row_to_item(r) for r in rows]


# ---------------------------------------------------------------------------
# action_scans — watermark + atomic lease
# ---------------------------------------------------------------------------

def get_scan(user_id: str, source: str) -> ActionScan | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM action_scans WHERE user_id = ? AND source = ?",
            (user_id, source),
        ).fetchone()
    return _row_to_scan(row) if row is not None else None


def acquire_scan_lease(
    user_id: str, source: str, *, lease_seconds: int = SCAN_LEASE_SECONDS
) -> ActionScan | None:
    """Claim the scan for (user, source). Steals a stale lease (crash recovery).
    Returns the scan row iff acquired; None if another scan holds a live lease."""
    now_dt = datetime.now(UTC)
    now = now_dt.isoformat()
    expiry = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
    with connect() as connection:
        connection.execute(
            "INSERT INTO action_scans (user_id, source, status, found_count)"
            " VALUES (?, ?, 'idle', 0) ON CONFLICT(user_id, source) DO NOTHING",
            (user_id, source),
        )
        cursor = connection.execute(
            """
            UPDATE action_scans
               SET status = 'running', lease_expires_at = ?, started_at = ?,
                   finished_at = NULL, found_count = 0, last_error = NULL
             WHERE user_id = ? AND source = ?
               AND (status != 'running' OR lease_expires_at IS NULL OR lease_expires_at < ?)
            """,
            (expiry, now, user_id, source, now),
        )
        connection.commit()
        if cursor.rowcount == 0:
            return None
    return get_scan(user_id, source)


def renew_scan_lease(
    user_id: str,
    source: str,
    lease_started_at: str,
    *,
    lease_seconds: int = SCAN_LEASE_SECONDS,
) -> bool:
    """Extend a live lease only if it is still owned by this scan worker."""
    now_dt = datetime.now(UTC)
    now = now_dt.isoformat()
    expiry = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE action_scans SET lease_expires_at = ?"
            " WHERE user_id = ? AND source = ? AND status = 'running'"
            " AND started_at = ? AND lease_expires_at >= ?",
            (expiry, user_id, source, lease_started_at, now),
        )
        connection.commit()
    return cursor.rowcount == 1


def advance_watermark(
    user_id: str, source: str, processed_through: str, *, lease_started_at: str
) -> bool:
    """Move the watermark forward only (monotonic). Callers pass the max
    internalDate of a *contiguous* fully-succeeded region. Only the worker that
    owns the active lease may advance it."""
    now = utc_now()
    with connect() as connection:
        cursor = connection.execute(
            """
            UPDATE action_scans
               SET processed_through = CASE
                       WHEN processed_through IS NULL
                         OR CAST(processed_through AS INTEGER) < CAST(? AS INTEGER) THEN ?
                       ELSE processed_through
                   END
             WHERE user_id = ? AND source = ?
               AND status = 'running' AND started_at = ?
               AND lease_expires_at >= ?
            """,
            (
                processed_through,
                processed_through,
                user_id,
                source,
                lease_started_at,
                now,
            ),
        )
        connection.commit()
    return cursor.rowcount == 1


def release_scan(
    user_id: str,
    source: str,
    *,
    lease_started_at: str,
    status: ScanStatus = "idle",
    error: str | None = None,
    found_count: int | None = None,
) -> ActionScan | None:
    """Release the lease at the end of a scan. Never advances the watermark —
    that is advance_watermark()'s job, called only on success."""
    now = utc_now()
    sets = ["status = ?", "lease_expires_at = NULL", "finished_at = ?", "last_error = ?"]
    params: list[Any] = [status, now, error]
    if found_count is not None:
        sets.append("found_count = ?")
        params.append(found_count)
    params.extend([user_id, source, lease_started_at])
    with connect() as connection:
        cursor = connection.execute(
            f"UPDATE action_scans SET {', '.join(sets)}"  # noqa: S608  Fixed SET clauses. All values are bound.
            " WHERE user_id = ? AND source = ? AND status = 'running' AND started_at = ?",
            params,
        )
        connection.commit()
        if cursor.rowcount == 0:
            return None
    return get_scan(user_id, source)


# ---------------------------------------------------------------------------
# Retention
# ---------------------------------------------------------------------------

def purge_stale_action_items(retention_days: int = 30) -> int:
    """Delete pills past the retention window. Completed items count from
    completion, still-pending ('live') items from creation, so no pill lingers
    beyond `retention_days`. Returns the number deleted."""
    cutoff = (datetime.now(UTC) - timedelta(days=retention_days)).isoformat()
    with connect() as connection:
        cursor = connection.execute(
            "DELETE FROM action_items WHERE COALESCE(completed_at, created_at) < ?",
            (cutoff,),
        )
        connection.commit()
        return cursor.rowcount
