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
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from backend.config.config import get_settings
from backend.persistence.db import connect, utc_now
from backend.persistence.ids import new_ulid

STAGED_TTL = timedelta(hours=24)
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


def _uploads_root() -> Path:
    root = Path(get_settings().database_path).resolve().parent / "uploads"
    root.mkdir(parents=True, exist_ok=True)
    return root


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


def stage_upload(user_id: str, filename: str, mime_type: str, data: bytes) -> dict[str, Any]:
    upload_id = new_ulid("up")
    user_dir = _uploads_root() / user_id
    user_dir.mkdir(parents=True, exist_ok=True)
    stored_path = user_dir / upload_id
    stored_path.write_bytes(data)

    now = datetime.now(UTC)
    expires_at = (now + STAGED_TTL).isoformat()
    with connect() as connection:
        connection.execute(
            "INSERT INTO uploads (id, user_id, filename, mime_type, size_bytes, sha256,"
            " stored_path, status, created_at, expires_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'staged', ?, ?)",
            (
                upload_id,
                user_id,
                filename,
                mime_type,
                len(data),
                hashlib.sha256(data).hexdigest(),
                str(stored_path),
                now.isoformat(),
                expires_at,
            ),
        )
        row = connection.execute("SELECT * FROM uploads WHERE id = ?", (upload_id,)).fetchone()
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


def delete_upload(user_id: str, upload_id: str) -> bool:
    with connect() as connection:
        row = connection.execute(
            "SELECT stored_path FROM uploads WHERE id = ? AND user_id = ?",
            (upload_id, user_id),
        ).fetchone()
        if row is None:
            return False
        connection.execute("DELETE FROM uploads WHERE id = ?", (upload_id,))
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
    """Delete bytes for any expired staged/consumed rows; mark them 'expired'."""
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, stored_path FROM uploads"
            " WHERE status IN ('staged', 'consumed') AND expires_at <= ?",
            (utc_now(),),
        ).fetchall()
        for row in rows:
            connection.execute("UPDATE uploads SET status = 'expired' WHERE id = ?", (row["id"],))
    for row in rows:
        Path(row["stored_path"]).unlink(missing_ok=True)
    return len(rows)
