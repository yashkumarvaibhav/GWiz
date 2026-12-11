"""Gmail panel mutations: compose/send, label modify, trash.

These endpoints are human-initiated (typed/clicked in the Gmail-shaped
panel), so they execute directly instead of going through the chat
confirmation gate. Tests monkeypatch the mutation runner and assert on the
argv it receives plus request validation behavior.
"""

from __future__ import annotations

import base64
import json

import pytest
from fastapi import HTTPException

from backend.api import panels
from backend.dependencies import CurrentUser
from backend.models.schemas import GmailSendRequest, GmailThreadModifyRequest
from backend.persistence.db import connect, utc_now


def _user() -> CurrentUser:
    return CurrentUser(session_id="sess-1", id="user-1", email="user@example.com")


@pytest.fixture(autouse=True)
def _clear_panel_cache():
    with panels._panel_cache_lock:
        panels._panel_cache.clear()
    yield
    with panels._panel_cache_lock:
        panels._panel_cache.clear()


def _decode_raw(raw: str) -> str:
    padded = raw + "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")


def test_send_builds_rfc822_with_threading_headers(monkeypatch) -> None:
    captured: dict[str, object] = {}

    # Sends travel over REST (`raw` must live in the request body — the gws
    # CLI's --params mapping can't express that), so stub _google_rest.
    def fake_rest(user_id, method, url, **kwargs):
        captured["user_id"] = user_id
        captured["method"] = method
        captured["url"] = url
        captured["json_body"] = kwargs.get("json_body")
        return {"id": "msg-9", "threadId": "thread-7", "labelIds": ["SENT"]}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    response = panels.send_gmail_message(
        GmailSendRequest(
            to=["alice@example.com"],
            cc=["bob@example.com"],
            subject="Re: Budget",
            body_text="Looks good to me.",
            thread_id="thread-7",
            in_reply_to="<orig-id@mail.example.com>",
            references="<root-id@mail.example.com>",
        ),
        current_user=_user(),
    )

    assert response.id == "msg-9"
    assert response.thread_id == "thread-7"
    assert response.label_ids == ["SENT"]

    assert captured["method"] == "POST"
    assert str(captured["url"]).endswith("/users/me/messages/send")
    params = captured["json_body"]
    assert params["threadId"] == "thread-7"

    decoded = _decode_raw(params["raw"])
    assert "To: alice@example.com" in decoded
    assert "Cc: bob@example.com" in decoded
    assert "Subject: Re: Budget" in decoded
    assert "In-Reply-To: <orig-id@mail.example.com>" in decoded
    assert "References: <root-id@mail.example.com>" in decoded
    assert "Looks good to me." in decoded


def test_send_rejects_missing_recipients_and_empty_message() -> None:
    with pytest.raises(HTTPException) as no_recipients:
        panels.send_gmail_message(
            GmailSendRequest(to=[], subject="Hi", body_text="x"),
            current_user=_user(),
        )
    assert no_recipients.value.status_code == 422

    with pytest.raises(HTTPException) as empty_message:
        panels.send_gmail_message(
            GmailSendRequest(to=["alice@example.com"]),
            current_user=_user(),
        )
    assert empty_message.value.status_code == 422

    with pytest.raises(HTTPException) as bad_address:
        panels.send_gmail_message(
            GmailSendRequest(to=["not-an-email"], subject="Hi"),
            current_user=_user(),
        )
    assert bad_address.value.status_code == 422


def test_send_invalidates_cached_gmail_reads(monkeypatch) -> None:
    with connect() as connection:
        for user in ("user-1", "user-2"):
            connection.execute(
                "INSERT INTO users (id, google_sub, email, created_at) VALUES (?, ?, ?, ?)",
                (user, user, f"{user}@example.com", utc_now()),
            )
    panels._panel_cache_put(("gmail_list", "user-1", "INBOX", "", "", 50), "stale")
    panels._panel_cache_put(("gmail_thread", "user-1", "thread-7"), "stale")
    panels._panel_cache_put(("gmail_list", "user-2", "INBOX", "", "", 50), "other-user")
    panels._panel_cache_put(("gmail_attachment", "user-1", "m", "a"), b"bytes")

    monkeypatch.setattr(panels, "_google_rest", lambda *a, **k: {"id": "msg-1"})
    panels.send_gmail_message(
        GmailSendRequest(to=["alice@example.com"], subject="Hi"),
        current_user=_user(),
    )

    assert panels._panel_cache_get(("gmail_list", "user-1", "INBOX", "", "", 50)) is None
    assert panels._panel_cache_get(("gmail_thread", "user-1", "thread-7")) is None
    assert panels._panel_cache_get(("gmail_list", "user-2", "INBOX", "", "", 50)) == "other-user"
    assert panels._panel_cache_get(("gmail_attachment", "user-1", "m", "a")) == b"bytes"


def test_modify_filters_labels_to_allowlist(monkeypatch) -> None:
    captured: dict[str, object] = {}

    # Modify goes over REST (the gws CLI stringifies the label arrays into a
    # bogus single label id — "Invalid label: [UNREAD]"), so stub _google_rest.
    def fake_rest(user_id, method, url, **kwargs):
        captured["url"] = url
        captured["json_body"] = kwargs.get("json_body")
        return {"id": "thread-1"}

    monkeypatch.setattr(panels, "_google_rest", fake_rest)

    result = panels.modify_gmail_thread(
        "thread-1",
        GmailThreadModifyRequest(add_label_ids=["STARRED", "TRASH"], remove_label_ids=["UNREAD", "SECRET"]),
        current_user=_user(),
    )

    assert result == {"id": "thread-1"}
    assert str(captured["url"]).endswith("/threads/thread-1/modify")
    body = captured["json_body"]
    assert body["addLabelIds"] == ["STARRED"]
    assert body["removeLabelIds"] == ["UNREAD"]


def test_modify_rejects_unsupported_labels_only() -> None:
    with pytest.raises(HTTPException) as exc:
        panels.modify_gmail_thread(
            "thread-1",
            GmailThreadModifyRequest(add_label_ids=["TRASH"]),
            current_user=_user(),
        )
    assert exc.value.status_code == 422


def test_inline_cid_images_emit_standard_base64_and_svg_uses_endpoint() -> None:
    attachments: dict[str, str] = {}
    payload = {
        "mimeType": "multipart/related",
        "parts": [
            {
                "mimeType": "image/png",
                "headers": [{"name": "Content-ID", "value": "<raster>"}],
                # base64url alphabet on purpose ("-" / "_") — the data: URI
                # must come out in the standard alphabet browsers accept.
                "body": {"data": "_-_-"},
            },
            {
                "mimeType": "image/svg+xml",
                "headers": [{"name": "Content-ID", "value": "<vector>"}],
                "body": {"data": "AAAA", "attachmentId": "att-svg"},
            },
        ],
    }

    panels._collect_inline_attachments("msg-1", payload, attachments)

    raster = attachments["raster"]
    assert raster.startswith("data:image/png;base64,")
    encoded = raster.split(",", 1)[1]
    assert "-" not in encoded and "_" not in encoded

    assert attachments["vector"].startswith("/panels/gmail/messages/msg-1/attachments/att-svg")


def test_trash_uses_dedicated_method(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_mutation(user_id: str, argv: list[str]) -> dict[str, object]:
        captured["argv"] = argv
        return {"id": "thread-3"}

    monkeypatch.setattr(panels, "_run_panel_gws_mutation", fake_mutation)

    result = panels.trash_gmail_thread("thread-3", current_user=_user())

    assert result == {"id": "thread-3"}
    assert captured["argv"][:4] == ["gmail", "users", "threads", "trash"]
    assert json.loads(captured["argv"][5]) == {"userId": "me", "id": "thread-3"}
