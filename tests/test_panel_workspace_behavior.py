import base64
import json
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import panels
from backend.dependencies import CurrentUser
from backend.services.gws import ExecutionOutcome


@pytest.fixture
def panel_client(monkeypatch):
    user = CurrentUser(session_id="test-session", id="panel-user", email="user@example.test")
    app = FastAPI()
    app.include_router(panels.router)
    app.dependency_overrides[panels.get_current_user] = lambda: user
    monkeypatch.setattr(panels, "_panel_cache", {})
    monkeypatch.setattr(panels, "get_user_identity", lambda user_id: {"id": user_id} if user_id == user.id else None)
    monkeypatch.setattr(panels, "_current_access_token", Mock(return_value="fake-panel-token"))
    monkeypatch.setattr(panels, "gws_exec", Mock(side_effect=AssertionError("unexpected gws call")))
    monkeypatch.setattr(panels, "execute_workspace_argv", Mock(side_effect=AssertionError("unexpected gws fan-out")))
    with TestClient(app) as client:
        yield client


@pytest.fixture
def google_http(monkeypatch):
    def unexpected(request):
        pytest.fail(f"Unexpected Google request {request.method} {request.url}")

    handler = Mock(side_effect=unexpected)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(panels.httpx, "request", client.request)
        yield handler


def test_gmail_listing_keeps_readable_threads_in_order_and_refresh_bypasses_cache(panel_client):
    listing = {
        "threads": [{"id": "t2", "snippet": "Fallback preview"}, None, {"id": "hidden"}, {"id": "t1"}],
        "nextPageToken": "page2",
    }
    panels.gws_exec.side_effect = None
    panels.gws_exec.return_value = SimpleNamespace(exit_code=0, result_json=listing)

    def thread_metadata(argv, access_token):
        params = json.loads(argv[-1])
        assert argv[:-1] == ["gmail", "users", "threads", "get", "--params"]
        assert params["format"] == "metadata" and params["metadataHeaders"] == ["Subject", "From", "To", "Date"]
        assert access_token == "fake-panel-token"
        thread_id = params["id"]
        if thread_id == "hidden":
            return ExecutionOutcome("cli", 2, "", 0, {"error": {"code": 403, "message": "not visible"}}, "")
        message = {
            "payload": {
                "headers": [
                    {"name": "From", "value": "Owner &lt;owner@example.test&gt;"},
                    {"name": "Subject", "value": "Budget &amp; notes"},
                ]
            },
            "labelIds": ["UNREAD", "STARRED"] if thread_id == "t2" else [],
        }
        return ExecutionOutcome("cli", 0, "", 0, {"id": thread_id, "messages": [message]}, "")

    panels.execute_workspace_argv.side_effect = thread_metadata
    url = "/panels/gmail/threads"
    filters = {"query": "is:unread", "page_token": "page1", "page_size": 3}

    result = panel_client.get(url, params=filters)

    assert result.status_code == 200
    data = result.json()
    assert [row["id"] for row in data["threads"]] == ["t2", "t1"]
    first = data["threads"][0]
    assert (first["subject"], first["sender"], first["snippet"]) == (
        "Budget & notes",
        "Owner <owner@example.test>",
        "Fallback preview",
    )
    assert first["unread"] and first["starred"]
    assert data["next_page_token"] == "page2"
    params = json.loads(panels.gws_exec.call_args.args[0][-1])
    assert params == {"userId": "me", "maxResults": 3, "labelIds": ["INBOX"], "q": "is:unread", "pageToken": "page1"}

    assert panel_client.get(url, params=filters).json() == data
    assert panels.gws_exec.call_count == 1
    assert panels._current_access_token.call_count == 1

    assert panel_client.get(url, params={**filters, "refresh": True}).json() == data
    assert panels.gws_exec.call_count == 2
    assert panels._current_access_token.call_count == 2
    read_ids = [json.loads(invocation.args[0][-1])["id"] for invocation in panels.execute_workspace_argv.call_args_list]
    assert Counter(read_ids) == {"t2": 2, "hidden": 2, "t1": 2}


def encode_part(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_gmail_thread_loads_inline_images_lazily_and_keeps_plain_text_available(panel_client):
    svg_part = {
        "mimeType": "image/svg+xml",
        "filename": "logo.svg",
        "headers": [{"name": "Content-ID", "value": "<logo>"}],
        "body": {"data": encode_part("<svg/>"), "attachmentId": "svg1", "size": 6},
    }
    png_part = {
        "mimeType": "image/png",
        "headers": [{"name": "Content-ID", "value": "<badge>"}],
        "body": {"data": encode_part("png bytes")},
    }
    mail = {
        "id": "m1",
        "snippet": "Preview",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [
                {"name": "Subject", "value": "Caf&eacute;"},
                {"name": "From", "value": "Sender"},
                {"name": "Reply-To", "value": "reply@example.test"},
            ],
            "parts": [
                None,
                {
                    "mimeType": "multipart/related",
                    "parts": [
                        {
                            "mimeType": "text/html",
                            "body": {
                                "data": encode_part(
                                    "<p>Meet &amp; greet</p><SCRIPT>hidden()</SCRIPT><style>.hidden{color:red}</style>"
                                    '<img src="cid:logo"><img src="cid:badge">'
                                )
                            },
                        },
                        svg_part,
                        png_part,
                    ],
                },
            ],
        },
    }
    panels.gws_exec.side_effect = None
    panels.gws_exec.return_value = SimpleNamespace(exit_code=0, result_json={"id": "t1", "messages": [None, mail]})

    result = panel_client.get("/panels/gmail/threads/t1")

    assert result.status_code == 200
    data = result.json()
    [message] = data["messages"]
    assert data["subject"] == "Café" and data["participants"] == ["Sender"]
    assert message["body"] == "Meet & greet" and message["reply_to"] == "reply@example.test"
    assert "/panels/gmail/messages/m1/attachments/svg1?mime=image%2Fsvg%2Bxml" in message["html_body"]
    assert 'src="data:image/png;base64,cG5nIGJ5dGVz"' in message["html_body"]
    assert message["attachments"] == [
        {"id": "svg1", "filename": "logo.svg", "mime_type": "image/svg+xml", "size_bytes": 6, "inline": True}
    ]
    assert panels.gws_exec.call_count == 1


@pytest.mark.parametrize(("mime", "disposition"), [("image/png", "inline"), ("image/svg+xml", "attachment")])
def test_gmail_attachment_download_reuses_bytes_and_sanitizes_filename(panel_client, mime, disposition):
    panels.gws_exec.side_effect = None
    panels.gws_exec.return_value = SimpleNamespace(exit_code=0, result_json={"data": encode_part("fixture")})
    url = "/panels/gmail/messages/m1/attachments/a1"

    result = panel_client.get(url, params={"mime": mime, "filename": 'bad/"name'})

    assert result.status_code == 200 and result.content == b"fixture"
    assert result.headers["Content-Type"] == mime
    assert result.headers["Content-Disposition"] == f'{disposition}; filename="bad__name"'
    assert result.headers["Content-Security-Policy"] == "sandbox"
    assert result.headers["X-Content-Type-Options"] == "nosniff"
    assert panel_client.get(url).content == b"fixture"
    assert panels.gws_exec.call_count == 1
    assert json.loads(panels.gws_exec.call_args.args[0][-1]) == {"id": "a1", "messageId": "m1", "userId": "me"}


def test_gmail_attachment_with_corrupt_encoding_is_unavailable(panel_client):
    panels.gws_exec.side_effect = None
    panels.gws_exec.return_value = SimpleNamespace(exit_code=0, result_json={"data": "a"})

    result = panel_client.get("/panels/gmail/messages/m1/attachments/a1")

    assert result.status_code == 404
    assert result.json()["detail"] == "Attachment could not be loaded."


@pytest.mark.parametrize(
    ("cli_result", "status", "detail"),
    [
        (
            SimpleNamespace(exit_code=2, result_json={"error": {"code": 403, "message": "Missing scope"}}),
            403,
            "Missing scope Grant the required Google Workspace access and retry.",
        ),
        (
            SimpleNamespace(exit_code=1, result_json={"stderr": " CLI failed  \n to initialize "}),
            502,
            "CLI failed to initialize",
        ),
        (SimpleNamespace(exit_code=0, result_json=["unexpected result"]), 502, "Unable to load Workspace panel data."),
        (FileNotFoundError("gws binary is not available"), 502, "gws binary is not available"),
    ],
)
def test_panel_gws_failures_return_actionable_http_errors(panel_client, cli_result, status, detail):
    if isinstance(cli_result, Exception):
        panels.gws_exec.side_effect = cli_result
    else:
        panels.gws_exec.side_effect = None
        panels.gws_exec.return_value = cli_result

    response = panel_client.get("/panels/calendar/events/evt1")

    assert response.status_code == status
    assert response.json() == {"detail": detail}


def test_calendar_detail_preserves_all_day_bounds_and_conference_link(panel_client):
    panels.gws_exec.side_effect = None
    panels.gws_exec.return_value = SimpleNamespace(
        exit_code=0,
        result_json={
            "id": "evt1",
            "summary": "Office holiday",
            "start": {"date": "2026-12-11"},
            "end": {"date": "2026-12-12"},
            "description": "<p>Closed &amp; quiet</p>",
            "recurrence": ["RRULE:FREQ=YEARLY", None],
            "conferenceData": {
                "conferenceSolution": {"name": "Meet"},
                "entryPoints": [None, {"uri": "https://meet.google.com/demo"}],
            },
            "attendees": [None, {"email": "guest@example.test", "responseStatus": "tentative"}],
            "organizer": {"email": "owner@example.test", "self": True},
        },
    )

    response = panel_client.get("/panels/calendar/events/evt1", params={"calendar_id": "team"})

    assert response.status_code == 200
    data = response.json()
    assert (data["calendar_id"], data["is_all_day"], data["start"], data["end"]) == (
        "team",
        True,
        "2026-12-11",
        "2026-12-12",
    )
    assert data["description"] == "Closed & quiet"
    assert (data["conference_label"], data["hangout_link"]) == ("Meet", "https://meet.google.com/demo")
    assert data["recurrence"] == ["RRULE:FREQ=YEARLY"]
    assert data["attendee_count"] == 1 and data["attendees"][0]["response_status"] == "tentative"
    assert data["organizer"]["self"] is True


def test_chat_dm_resolves_member_names_and_shows_attachment_only_messages(panel_client, google_http):
    def send(request):
        assert request.headers["Authorization"] == "Bearer fake-panel-token"
        if request.url.path == "/v1/people:batchGet":
            assert set(request.url.params.get_list("resourceNames")) == {"people/me1", "people/other"}
        payloads = {
            "/v1/people/me": {"resourceName": "people/me1"},
            "/v1/people:batchGet": {
                "responses": [
                    None,
                    {
                        "person": {
                            "resourceName": "people/other",
                            "names": [
                                {"displayName": "Rae &amp; Co."},
                            ],
                        }
                    },
                ]
            },
            "/v1/spaces/dm/members": {
                "memberships": [
                    {"member": {"name": "users/me1"}, "type": "HUMAN"},
                    {"member": {"name": "users/other"}, "type": "HUMAN"},
                    {"member": {"name": "users/bot", "displayName": "Bot"}, "type": "BOT"},
                ]
            },
            "/v1/spaces/dm": {"spaceType": "DIRECT_MESSAGE"},
            "/v1/spaces/dm/messages": {
                "messages": [
                    {"name": "spaces/dm/messages/new", "sender": {"name": "users/me1"}, "text": "Thanks!"},
                    {
                        "name": "spaces/dm/messages/old",
                        "sender": {"name": "users/other"},
                        "attachment": [
                            {"contentName": "Budget.xlsx"},
                            {"contentType": "image/png"},
                            {},
                        ],
                        "annotations": [
                            {"type": "USER_MENTION"},
                            {"type": "RICH_LINK", "richLinkMetadata": {"richLinkType": "MEET_SPACE"}},
                        ],
                    },
                ]
            },
        }
        return httpx.Response(200, json=payloads[request.url.path])

    google_http.side_effect = send

    response = panel_client.get("/panels/chat/spaces/dm/messages")

    assert response.status_code == 200
    data = response.json()
    assert data["display_name"] == "Rae & Co."
    assert [(member["user_id"], member["is_self"]) for member in data["members"]] == [
        ("me1", True),
        ("other", False),
        ("bot", False),
    ]
    old, new = data["messages"]
    assert old["id"] == "old" and old["sender_name"] == "Rae & Co."
    assert old["attachment_names"] == ["Budget.xlsx", "image/png", "Attachment"]
    assert old["link_labels"] == ["Video call"]
    assert new["id"] == "new" and new["is_self"] and new["text"] == "Thanks!"
    assert google_http.call_count == 5


@pytest.mark.parametrize(
    ("reply", "status", "detail"),
    [
        (httpx.ReadTimeout("deadline exceeded"), 502, "Drive request failed: ReadTimeout"),
        (httpx.Response(403), 403, "Google rejected the request. Try reconnecting your account."),
        (httpx.Response(400, json={"error": {"message": "Message rejected"}}), 502, "Message rejected"),
        (httpx.Response(502, text="gateway unavailable"), 502, "Drive rejected the request."),
    ],
)
def test_chat_panel_send_reports_google_failures(panel_client, google_http, reply, status, detail):
    if isinstance(reply, Exception):
        google_http.side_effect = reply
    else:
        google_http.side_effect = None
        google_http.return_value = reply

    result = panel_client.post("/panels/chat/spaces/dm/messages", json={"text": "  First line \r\n Second line  "})

    assert result.status_code == status and result.json()["detail"] == detail
    [request] = google_http.call_args.args
    assert request.method == "POST" and request.url.path == "/v1/spaces/dm/messages"
    assert json.loads(request.content) == {"text": "First line\nSecond line"}
