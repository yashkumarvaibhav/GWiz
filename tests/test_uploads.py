"""Upload quotas, attachment viewing, and 24 h expiry behaviour.

The autouse hermetic-DB fixture (tests/conftest.py) gives each test a fresh
schema-initialised SQLite file, so these call the store/endpoint functions
directly against it. Foreign keys are ON, so a real users row is required
before staging.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from backend.api import uploads as uploads_api
from backend.api.sessions import _enforce_batch_attachment_quota
from backend.dependencies import CurrentUser
from backend.models.schemas import PostMessageRequest, ViewContext, ViewContextAttachment
from backend.persistence.db import connect, utc_now
from backend.services import uploads_store


def _request(method: str = "GET") -> Request:
    return Request({"type": "http", "method": method, "headers": [], "query_string": b"", "path": "/"})


def _user(user_id: str = "u-1") -> CurrentUser:
    with connect() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO users (id, google_sub, email, name, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, f"sub-{user_id}", f"{user_id}@test.local", "Tester", utc_now()),
        )
    return CurrentUser(session_id=f"sess-{user_id}", id=user_id, email=f"{user_id}@test.local")


def _insert_row(user_id: str, *, size_bytes: int, status: str = "staged", created_delta=None, expires_delta=None) -> str:
    """Insert a synthetic uploads row (no bytes on disk) for cap/usage tests."""
    now = datetime.now(UTC)
    created = now + (created_delta or timedelta(0))
    expires = now + (expires_delta if expires_delta is not None else timedelta(hours=24))
    upload_id = f"up-{user_id}-{uuid4().hex}"
    with connect() as connection:
        connection.execute(
            "INSERT INTO uploads (id, user_id, filename, mime_type, size_bytes, sha256,"
            " stored_path, status, created_at, expires_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (upload_id, user_id, "f.bin", "application/octet-stream", size_bytes, "x",
             f"/tmp/{upload_id}", status, created.isoformat(), expires.isoformat()),
        )
    return upload_id


# --- daily quota ------------------------------------------------------------


def test_daily_file_count_cap(monkeypatch) -> None:
    monkeypatch.setattr(uploads_store, "MAX_DAILY_FILES", 3)
    user = _user().id
    for _ in range(3):
        uploads_store.stage_upload(user, "a.txt", "text/plain", b"hi")
    with pytest.raises(uploads_store.UploadQuotaError):
        uploads_store.stage_upload(user, "a.txt", "text/plain", b"hi")


def test_daily_byte_cap(monkeypatch) -> None:
    monkeypatch.setattr(uploads_store, "MAX_DAILY_BYTES", 10)
    user = _user().id
    uploads_store.stage_upload(user, "a.txt", "text/plain", b"12345")
    with pytest.raises(uploads_store.UploadQuotaError):
        uploads_store.stage_upload(user, "b.txt", "text/plain", b"123456")  # 5 + 6 > 10


def test_delete_then_reupload_does_not_bypass_daily_cap(monkeypatch) -> None:
    monkeypatch.setattr(uploads_store, "MAX_DAILY_FILES", 2)
    user = _user().id
    first = uploads_store.stage_upload(user, "a.txt", "text/plain", b"hi")
    uploads_store.stage_upload(user, "b.txt", "text/plain", b"hi")
    # Soft-delete keeps the row counted, so a third still trips the cap.
    assert uploads_store.delete_upload(user, first["id"]) is True
    with pytest.raises(uploads_store.UploadQuotaError):
        uploads_store.stage_upload(user, "c.txt", "text/plain", b"hi")


def test_daily_usage_counts_all_statuses_in_window() -> None:
    user = _user().id
    _insert_row(user, size_bytes=100, status="staged")
    _insert_row(user, size_bytes=200, status="consumed")
    _insert_row(user, size_bytes=400, status="expired")
    _insert_row(user, size_bytes=800, status="deleted")
    # A row outside the rolling window must not count.
    _insert_row(user, size_bytes=9999, status="staged", created_delta=timedelta(hours=-25), expires_delta=timedelta(hours=-1))
    count, total = uploads_store.daily_usage(user)
    assert count == 4
    assert total == 1500


# --- per-message ("at once") batch quota ------------------------------------


def test_batch_file_count_cap() -> None:
    user = _user()
    ids = [_insert_row(user.id, size_bytes=10) for _ in range(6)]
    payload = PostMessageRequest(
        text="here",
        view_context=ViewContext(
            active_service="chat",
            attachments=[ViewContextAttachment(upload_id=i, filename="f") for i in ids],
        ),
    )
    with pytest.raises(HTTPException) as exc:
        _enforce_batch_attachment_quota(user.id, payload)
    assert exc.value.status_code == 413


def test_batch_byte_cap_uses_authoritative_sizes() -> None:
    user = _user()
    big = 30 * 1024 * 1024
    ids = [_insert_row(user.id, size_bytes=big) for _ in range(4)]  # 120 MB > 100 MB
    payload = PostMessageRequest(
        text="here",
        view_context=ViewContext(
            active_service="chat",
            # Client under-reports sizes; the server must ignore that.
            attachments=[ViewContextAttachment(upload_id=i, filename="f", size_bytes=1) for i in ids],
        ),
    )
    with pytest.raises(HTTPException) as exc:
        _enforce_batch_attachment_quota(user.id, payload)
    assert exc.value.status_code == 413


def test_batch_dedupes_repeated_ids() -> None:
    user = _user()
    uid = _insert_row(user.id, size_bytes=10)
    count, total = uploads_store.authoritative_batch_size(user.id, [uid, uid, uid])
    assert count == 1  # a repeated id must not inflate the count
    assert total == 10


def test_batch_within_limits_passes() -> None:
    user = _user()
    ids = [_insert_row(user.id, size_bytes=1024) for _ in range(3)]
    payload = PostMessageRequest(
        text="ok",
        view_context=ViewContext(
            active_service="chat",
            attachments=[ViewContextAttachment(upload_id=i, filename="f") for i in ids],
        ),
    )
    _enforce_batch_attachment_quota(user.id, payload)  # no raise


# --- content endpoint + presence -------------------------------------------


def test_get_content_serves_bytes_and_safe_headers() -> None:
    user = _user()
    record = uploads_store.stage_upload(user.id, "note.txt", "text/plain", b"hello world")
    response = uploads_api.get_upload_content(record["id"], _request(), current_user=user)
    assert response.status_code == 200
    assert response.body == b"hello world"
    # text/plain is not a passive type -> download, sandboxed, never cached.
    assert response.headers["Content-Disposition"].startswith("attachment")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Security-Policy"] == "sandbox"
    assert response.headers["Cache-Control"] == "private, no-store"


def test_get_content_image_is_inline_and_sandboxed() -> None:
    user = _user()
    record = uploads_store.stage_upload(user.id, "p.png", "image/png", b"\x89PNG")
    response = uploads_api.get_upload_content(record["id"], _request(), current_user=user)
    assert response.headers["Content-Disposition"].startswith("inline")
    # Passive images render inline but are still sandboxed defensively.
    assert response.headers["Content-Security-Policy"] == "sandbox"


def test_get_content_pdf_is_inline_without_sandbox() -> None:
    user = _user()
    record = uploads_store.stage_upload(user.id, "doc.pdf", "application/pdf", b"%PDF-1.4")
    response = uploads_api.get_upload_content(record["id"], _request(), current_user=user)
    assert response.headers["Content-Disposition"].startswith("inline")
    # PDF is the one sandbox exemption (the directive breaks built-in viewers).
    assert "Content-Security-Policy" not in response.headers


def test_head_probe_available_then_gone() -> None:
    user = _user()
    record = uploads_store.stage_upload(user.id, "h.txt", "text/plain", b"data")
    head = uploads_api.get_upload_content(record["id"], _request("HEAD"), current_user=user)
    assert head.status_code == 200
    assert head.body == b""  # HEAD carries headers only, never the bytes
    uploads_store.delete_upload(user.id, record["id"])
    with pytest.raises(HTTPException) as exc:
        uploads_api.get_upload_content(record["id"], _request("HEAD"), current_user=user)
    assert exc.value.status_code == 410


def test_get_content_non_ascii_filename_is_header_safe() -> None:
    user = _user()
    record = uploads_store.stage_upload(user.id, "报告_\U0001F600.txt", "text/plain", b"x")
    response = uploads_api.get_upload_content(record["id"], _request(), current_user=user)
    # HTTP headers are Latin-1; the disposition must encode without raising.
    response.headers["Content-Disposition"].encode("latin-1")


def test_get_content_expired_returns_410() -> None:
    user = _user()
    record = uploads_store.stage_upload(user.id, "old.txt", "text/plain", b"data")
    with connect() as connection:
        connection.execute(
            "UPDATE uploads SET expires_at = ? WHERE id = ?",
            ((datetime.now(UTC) - timedelta(minutes=1)).isoformat(), record["id"]),
        )
    with pytest.raises(HTTPException) as exc:
        uploads_api.get_upload_content(record["id"], _request(), current_user=user)
    assert exc.value.status_code == 410


def test_get_content_other_users_id_returns_410() -> None:
    owner = _user("owner")
    record = uploads_store.stage_upload(owner.id, "secret.txt", "text/plain", b"data")
    intruder = _user("intruder")
    with pytest.raises(HTTPException) as exc:
        uploads_api.get_upload_content(record["id"], _request(), current_user=intruder)
    assert exc.value.status_code == 410  # no info leak: same as expired/unknown


def test_upload_presence_states() -> None:
    user = _user().id
    readable = uploads_store.stage_upload(user, "r.txt", "text/plain", b"x")
    assert uploads_store.upload_presence(user, readable["id"]) == "readable"

    consumed = uploads_store.stage_upload(user, "c.txt", "text/plain", b"x")
    uploads_store.mark_consumed(user, consumed["id"], "drive:123")
    assert uploads_store.upload_presence(user, consumed["id"]) == "readable"

    deleted = uploads_store.stage_upload(user, "d.txt", "text/plain", b"x")
    uploads_store.delete_upload(user, deleted["id"])
    assert uploads_store.upload_presence(user, deleted["id"]) == "absent"

    expired = uploads_store.stage_upload(user, "e.txt", "text/plain", b"x")
    with connect() as connection:
        connection.execute(
            "UPDATE uploads SET expires_at = ? WHERE id = ?",
            ((datetime.now(UTC) - timedelta(minutes=1)).isoformat(), expired["id"]),
        )
    assert uploads_store.upload_presence(user, expired["id"]) == "expired"

    assert uploads_store.upload_presence(user, "up-nope") == "absent"


def test_purge_hard_deletes_rows_past_window() -> None:
    user = _user().id
    old = _insert_row(user, size_bytes=10, status="expired", created_delta=timedelta(hours=-25), expires_delta=timedelta(hours=-1))
    fresh = uploads_store.stage_upload(user, "f.txt", "text/plain", b"x")
    uploads_store.purge_expired_uploads()
    with connect() as connection:
        rows = {r["id"] for r in connection.execute("SELECT id FROM uploads WHERE user_id = ?", (user,)).fetchall()}
    assert old not in rows  # outside the window -> hard-deleted
    assert fresh["id"] in rows
