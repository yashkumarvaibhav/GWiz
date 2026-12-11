"""Staged uploads for agent-mediated file hand-off.

Storage rules (user-set):
- Only agent-mediated attachments are staged here, for at most 24 hours,
  after which ``purge_expired_uploads`` deletes the bytes.
- A successful Drive hand-off marks the row ``consumed`` (audit trail) but
  keeps the bytes until the 24 h TTL, so the SAME file can still be read
  after it was uploaded — needed for multi-action turns like "explain this
  and send it". A consumed row is no longer offered for re-upload.
- Direct panel uploads stream straight through to Google and never touch
  this store.

Quotas:
- Per file: ``MAX_UPLOAD_BYTES`` — enforced by ``POST /uploads`` before it
  calls ``stage_upload`` (so the request body read is bounded too).
- Per single compose action ("at once"): ``MAX_BATCH_FILES`` /
  ``MAX_BATCH_BYTES`` — enforced when the message is sent, against that
  message's attachment ids and their authoritative stored sizes.
- Per user per rolling 24 h: ``MAX_DAILY_FILES`` / ``MAX_DAILY_BYTES`` —
  enforced atomically at stage time so concurrent uploads can't overshoot.
  Rows are soft-deleted (status ``deleted``) rather than removed so a
  delete-then-reupload loop can't slip past the daily counter; rows older
  than the window are hard-deleted by ``purge_expired_uploads``.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
from collections.abc import Iterable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from backend.config.config import get_settings
from backend.persistence.db import connect, utc_now
from backend.persistence.ids import new_ulid

STAGED_TTL = timedelta(hours=24)
DAILY_WINDOW = timedelta(hours=24)

MAX_UPLOAD_BYTES = 25 * 1024 * 1024

MAX_BATCH_FILES = 5
MAX_BATCH_BYTES = 100 * 1024 * 1024

MAX_DAILY_FILES = 10
MAX_DAILY_BYTES = 250 * 1024 * 1024


class UploadQuotaError(Exception):
    """Raised when staging a file would exceed the rolling-24 h user quota.

    Carries a user-facing ``detail`` the API layer surfaces as a 429.
    """

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _uploads_root() -> Path:
    return Path(get_settings().database_path).resolve().parent / "uploads"


def remove_account_upload_files(user_id: str, stored_paths: Iterable[str]) -> None:
    for path in stored_paths:
        Path(path).unlink(missing_ok=True)
    user_dir = _uploads_root() / user_id
    if user_dir.exists():
        shutil.rmtree(user_dir)


def _row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "filename": row["filename"],
        "mime_type": row["mime_type"],
        "size_bytes": row["size_bytes"],
        "sha256": row["sha256"],
        "status": row["status"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
    }


def daily_usage(user_id: str, now: datetime | None = None) -> tuple[int, int]:
    """(file count, total bytes) the user staged within the rolling window.

    Counts every row created in the window regardless of status — including
    soft-deleted and expired ones — so deleting or letting a file expire
    never frees daily allowance early.
    """
    now = now or datetime.now(UTC)
    window_start = (now - DAILY_WINDOW).isoformat()
    with connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS count, COALESCE(SUM(size_bytes), 0) AS total"
            " FROM uploads WHERE user_id = ? AND created_at > ?",
            (user_id, window_start),
        ).fetchone()
    return int(row["count"]), int(row["total"])


def stage_upload(user_id: str, filename: str, mime_type: str, data: bytes) -> dict[str, Any]:
    upload_id = new_ulid("up")
    user_dir = _uploads_root() / user_id
    user_dir.mkdir(parents=True, exist_ok=True)
    stored_path = user_dir / upload_id
    size = len(data)

    now = datetime.now(UTC)
    expires_at = (now + STAGED_TTL).isoformat()
    window_start = (now - DAILY_WINDOW).isoformat()

    # Write the bytes to disk BEFORE opening the write transaction so a large
    # filesystem write never blocks other DB writers — the BEGIN IMMEDIATE lock
    # below then wraps only the quick quota check + insert. Any later failure
    # (quota or otherwise) unlinks the file we wrote.
    stored_path.write_bytes(data)

    # The daily check and the insert must be one atomic step or two concurrent
    # uploads could both pass the check and overshoot the cap. BEGIN IMMEDIATE
    # takes the write lock up front, serialising the read-modify-write.
    connection = connect()
    connection.isolation_level = None
    try:
        connection.execute("BEGIN IMMEDIATE")
        usage = connection.execute(
            "SELECT COUNT(*) AS count, COALESCE(SUM(size_bytes), 0) AS total"
            " FROM uploads WHERE user_id = ? AND created_at > ?",
            (user_id, window_start),
        ).fetchone()
        used_count = int(usage["count"])
        used_bytes = int(usage["total"])
        if used_count + 1 > MAX_DAILY_FILES:
            connection.execute("ROLLBACK")
            raise UploadQuotaError(
                f"Daily upload limit reached ({MAX_DAILY_FILES} files per 24 hours). "
                "Try again later."
            )
        if used_bytes + size > MAX_DAILY_BYTES:
            connection.execute("ROLLBACK")
            raise UploadQuotaError(
                f"Daily upload size limit reached ({MAX_DAILY_BYTES // (1024 * 1024)} MB per "
                "24 hours). Try again later."
            )
        connection.execute(
            "INSERT INTO uploads (id, user_id, filename, mime_type, size_bytes, sha256,"
            " stored_path, status, created_at, expires_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'staged', ?, ?)",
            (
                upload_id,
                user_id,
                filename,
                mime_type,
                size,
                hashlib.sha256(data).hexdigest(),
                str(stored_path),
                now.isoformat(),
                expires_at,
            ),
        )
        row = connection.execute("SELECT * FROM uploads WHERE id = ?", (upload_id,)).fetchone()
        connection.execute("COMMIT")
    except Exception:
        with suppress(sqlite3.Error):
            connection.execute("ROLLBACK")
        stored_path.unlink(missing_ok=True)
        raise
    finally:
        connection.close()
    return _row_to_dict(row)


def list_staged_uploads(user_id: str) -> list[dict[str, Any]]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM uploads WHERE user_id = ? AND status = 'staged' AND expires_at > ?"
            " ORDER BY created_at DESC",
            (user_id, utc_now()),
        ).fetchall()
    return [_row_to_dict(row) for row in rows]


def get_staged_upload(user_id: str, upload_id: str) -> dict[str, Any] | None:
    """A still-stageable upload: only 'staged' rows (not yet handed off).

    This gates the upload affordance and the [ATTACHMENTS] "uploadable"
    announcement, so a file is never offered for upload twice.
    """
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM uploads WHERE id = ? AND user_id = ? AND status = 'staged'"
            " AND expires_at > ?",
            (upload_id, user_id, utc_now()),
        ).fetchone()
    return _row_to_dict(row) if row else None


def get_readable_upload(user_id: str, upload_id: str) -> dict[str, Any] | None:
    """An upload whose bytes are still readable: 'staged' OR 'consumed'.

    Reading does not consume; a file uploaded earlier this conversation is
    still readable until the 24 h TTL purges it. Order-independence for
    read+upload turns depends on this.
    """
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM uploads WHERE id = ? AND user_id = ?"
            " AND status IN ('staged', 'consumed') AND expires_at > ?",
            (upload_id, user_id, utc_now()),
        ).fetchone()
    return _row_to_dict(row) if row else None


def read_staged_bytes(user_id: str, upload_id: str) -> tuple[dict[str, Any], bytes] | None:
    record = get_readable_upload(user_id, upload_id)
    if record is None:
        return None
    with connect() as connection:
        row = connection.execute("SELECT stored_path FROM uploads WHERE id = ?", (upload_id,)).fetchone()
    path = Path(row["stored_path"])
    if not path.is_file():
        return None
    return record, path.read_bytes()


def authoritative_batch_size(user_id: str, upload_ids: list[str]) -> tuple[int, int]:
    """(#attachments, total authoritative bytes) for one message's attachments.

    Trusts the stored sizes, never the client-reported ones, so the per-message
    ("at once") cap can't be spoofed from the browser. De-dupes ids so a
    repeated upload_id can't inflate the count (matching how the agent collects
    turn attachments).
    """
    ids = list(dict.fromkeys(str(upload_id) for upload_id in upload_ids if upload_id))
    if not ids:
        return 0, 0
    placeholders = ",".join("?" for _ in ids)
    with connect() as connection:
        row = connection.execute(
            f"SELECT COALESCE(SUM(size_bytes), 0) AS total FROM uploads"  # noqa: S608  Only '?' placeholders. Values are bound.
            f" WHERE user_id = ? AND id IN ({placeholders})",
            (user_id, *ids),
        ).fetchone()
    return len(ids), int(row["total"])


def upload_presence(user_id: str, upload_id: str) -> str:
    """'readable' | 'expired' | 'absent' for an attachment id.

    'expired' is reserved for a row the user owns whose bytes the 24 h TTL
    dropped — the only case that warrants the "not retained" message. Unknown
    or user-deleted ids are 'absent'.
    """
    with connect() as connection:
        row = connection.execute(
            "SELECT status, expires_at FROM uploads WHERE id = ? AND user_id = ?",
            (upload_id, user_id),
        ).fetchone()
    if row is None:
        return "absent"
    status = str(row["status"])
    if status in ("staged", "consumed") and str(row["expires_at"]) > utc_now():
        return "readable"
    if status == "deleted":
        return "absent"
    return "expired"


def delete_upload(user_id: str, upload_id: str) -> bool:
    """Soft-delete: drop the bytes but keep the row so it still counts toward
    the rolling daily quota (a hard delete would let delete-then-reupload
    bypass the cap). purge_expired_uploads hard-deletes it past the window."""
    with connect() as connection:
        row = connection.execute(
            "SELECT stored_path FROM uploads WHERE id = ? AND user_id = ?",
            (upload_id, user_id),
        ).fetchone()
        if row is None:
            return False
        connection.execute("UPDATE uploads SET status = 'deleted' WHERE id = ?", (upload_id,))
    Path(row["stored_path"]).unlink(missing_ok=True)
    return True


def mark_consumed(user_id: str, upload_id: str, consumed_into: str) -> None:
    """Record a successful Drive hand-off.

    Keeps the bytes (until the 24 h TTL) so the same file stays readable
    after upload; flips status to 'consumed' so it is not offered for
    re-upload. purge_expired_uploads deletes the bytes at expiry.
    """
    with connect() as connection:
        row = connection.execute(
            "SELECT id FROM uploads WHERE id = ? AND user_id = ?",
            (upload_id, user_id),
        ).fetchone()
        if row is None:
            return
        connection.execute(
            "UPDATE uploads SET status = 'consumed', consumed_at = ?, consumed_into = ? WHERE id = ?",
            (utc_now(), consumed_into, upload_id),
        )


def purge_expired_uploads() -> int:
    """Delete bytes for expired staged/consumed rows (marking them 'expired'),
    then hard-delete rows older than the daily window to keep the table bounded.

    Hard-deletion is gated on expiry too, so it can never drop a row whose
    bytes are still readable, and only removes rows already outside the rolling
    daily-quota window. Returns the number of rows newly expired."""
    now = datetime.now(UTC)
    now_iso = now.isoformat()
    window_start = (now - DAILY_WINDOW).isoformat()
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, stored_path FROM uploads"
            " WHERE status IN ('staged', 'consumed') AND expires_at <= ?",
            (now_iso,),
        ).fetchall()
        for row in rows:
            connection.execute("UPDATE uploads SET status = 'expired' WHERE id = ?", (row["id"],))
        connection.execute(
            "DELETE FROM uploads WHERE created_at <= ? AND expires_at <= ?",
            (window_start, now_iso),
        )
    for row in rows:
        Path(row["stored_path"]).unlink(missing_ok=True)
    return len(rows)
