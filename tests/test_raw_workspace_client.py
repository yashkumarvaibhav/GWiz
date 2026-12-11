import base64
import json
from email import policy
from email.parser import BytesParser

import httpx
import pytest

from backend.services import raw_workspace_client as workspace


@pytest.fixture
def google_rest(monkeypatch):
    calls = []
    replies = []

    def send(request):
        calls.append(request)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    with httpx.Client(transport=httpx.MockTransport(send)) as client:
        monkeypatch.setattr(workspace.httpx, "get", client.get)
        monkeypatch.setattr(workspace.httpx, "post", client.post)
        yield calls, replies


def dispatch(path, params=None, body=None):
    argv = path.split()
    if params is not None:
        argv.extend(["--params", json.dumps(params)])
    if body is not None:
        argv.extend(["--json", json.dumps(body)])
    return workspace.dispatch(argv + ["--format", "json"], "fake-access-token")


@pytest.mark.parametrize(
    ("path", "params", "host", "url_path", "query"),
    [
        (
            "gmail users messages list",
            {"q": "is:unread café"},
            "gmail.googleapis.com",
            "/gmail/v1/users/me/messages",
            {"q": "is:unread café"},
        ),
        (
            "gmail users messages get",
            {"id": "m1", "format": "full"},
            "gmail.googleapis.com",
            "/gmail/v1/users/me/messages/m1",
            {"format": "full"},
        ),
        (
            "gmail users threads list",
            {"pageToken": "next+page"},
            "gmail.googleapis.com",
            "/gmail/v1/users/me/threads",
            {"pageToken": "next+page"},
        ),
        ("gmail users threads get", {"id": "t1"}, "gmail.googleapis.com", "/gmail/v1/users/me/threads/t1", {}),
        (
            "calendar events list",
            {"timeMin": "2026-12-11T09:00:00+05:30"},
            "www.googleapis.com",
            "/calendar/v3/calendars/primary/events",
            {"timeMin": "2026-12-11T09:00:00+05:30"},
        ),
        (
            "calendar events get",
            {"calendarId": "team@example.test", "id": "event1"},
            "www.googleapis.com",
            "/calendar/v3/calendars/team@example.test/events/event1",
            {},
        ),
        (
            "calendar calendarList list",
            {"minAccessRole": "writer"},
            "www.googleapis.com",
            "/calendar/v3/users/me/calendarList",
            {"minAccessRole": "writer"},
        ),
        (
            "drive files get",
            {"fileId": "file1", "fields": "id,name"},
            "www.googleapis.com",
            "/drive/v3/files/file1",
            {"fields": "id,name"},
        ),
    ],
)
def test_reads_send_path_identifiers_and_query_separately(google_rest, path, params, host, url_path, query):
    calls, replies = google_rest
    replies.append(httpx.Response(200, json={"fixture": "google response"}))

    result = dispatch(path, params)

    [request] = calls
    assert request.method == "GET"
    assert (request.url.host, request.url.path, dict(request.url.params)) == (host, url_path, query)
    assert request.headers["authorization"] == "Bearer fake-access-token"
    assert request.headers["accept"] == "application/json"
    assert result.ok and result.via_fallback and not result.via_demo
    assert result.http_status == 200
    assert result.payload == {"fixture": "google response"}


def test_drive_listing_requests_display_fields_and_next_page_by_default(google_rest):
    calls, replies = google_rest
    listing = {"files": [{"id": "f1", "name": "Agenda", "mimeType": "text/plain"}], "nextPageToken": "p2"}
    replies.append(httpx.Response(200, json=listing))

    result = dispatch("drive files list", {"q": "trashed = false"})

    [request] = calls
    assert request.url.path == "/drive/v3/files"
    assert request.url.params["q"] == "trashed = false"
    fields = request.url.params["fields"]
    assert fields.startswith("files(id,name,mimeType,")
    assert "webViewLink" in fields
    assert fields.endswith(",nextPageToken")
    assert result.payload == listing


@pytest.mark.parametrize("field", ["raw", "to"])
def test_send_in_thread_accepts_encoded_mail_or_builds_mime(google_rest, field):
    calls, replies = google_rest
    replies.append(httpx.Response(200, json={"id": "m2", "threadId": "t1"}))
    body = (
        {"raw": "b3BhcXVl"}
        if field == "raw"
        else {
            "to": ["one@example.test", "", "two@example.test"],
            "cc": "cc@example.test",
            "bcc": ["bcc@example.test"],
            "subject": "Re: Café",
            "body": "See you at noon.",
        }
    )

    result = dispatch("gmail users messages send", {"threadId": "t1"}, body)

    [request] = calls
    assert request.method == "POST"
    assert request.url.path == "/gmail/v1/users/me/messages/send"
    sent = json.loads(request.content)
    assert set(sent) == {"raw", "threadId"}
    assert sent["threadId"] == "t1"
    if field == "raw":
        assert sent["raw"] == body["raw"]
    else:
        raw = sent["raw"]
        mail = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        assert [a.addr_spec for a in mail["To"].addresses] == ["one@example.test", "two@example.test"]
        assert (str(mail["Cc"]), str(mail["Bcc"]), str(mail["Subject"])) == (
            "cc@example.test",
            "bcc@example.test",
            "Re: Café",
        )
        assert mail.get_content().strip() == "See you at noon."
    assert result.ok and result.payload == {"id": "m2", "threadId": "t1"}


@pytest.mark.parametrize(
    ("path", "params", "body", "url_path", "query", "expected_body"),
    [
        (
            "gmail users threads modify",
            {"id": "t1", "ignored": True},
            {"removeLabelIds": ["INBOX"]},
            "/gmail/v1/users/me/threads/t1/modify",
            {},
            {"removeLabelIds": ["INBOX"]},
        ),
        ("gmail users threads trash", {"id": "t1"}, {}, "/gmail/v1/users/me/threads/t1/trash", {}, {}),
        (
            "calendar events insert",
            {"calendarId": "team", "sendUpdates": "all", "conferenceDataVersion": 1},
            {"summary": "Sync", "start": {"date": "2026-12-11"}, "end": {"date": "2026-12-12"}},
            "/calendar/v3/calendars/team/events",
            {"sendUpdates": "all", "conferenceDataVersion": "1"},
            {"summary": "Sync", "start": {"date": "2026-12-11"}, "end": {"date": "2026-12-12"}},
        ),
        (
            "calendar freebusy query",
            {},
            {"items": [{"id": "primary"}], "timeMin": "2026-12-11T00:00:00Z", "timeMax": "2026-12-12T00:00:00Z"},
            "/calendar/v3/freeBusy",
            {},
            {"items": [{"id": "primary"}], "timeMin": "2026-12-11T00:00:00Z", "timeMax": "2026-12-12T00:00:00Z"},
        ),
    ],
)
def test_post_keeps_control_params_out_of_json_body(google_rest, path, params, body, url_path, query, expected_body):
    calls, replies = google_rest
    replies.append(httpx.Response(204))

    result = dispatch(path, params, body)

    [request] = calls
    assert request.method == "POST"
    assert request.url.path == url_path
    assert dict(request.url.params) == query
    assert json.loads(request.content) == expected_body
    assert result.ok and result.http_status == 204 and result.payload == {}


@pytest.mark.parametrize(
    ("path", "params", "message"),
    [
        ("gmail users messages get", {}, "requires `id`"),
        ("gmail users threads get", {}, "requires `id`"),
        ("gmail users messages send", {}, "requires `raw or to`"),
        ("gmail users threads modify", {}, "requires `id`"),
        ("gmail users threads trash", {}, "requires `id`"),
        ("calendar events get", {}, "requires `eventId`"),
        ("calendar events insert", {"sendUpdates": "all"}, "requires `event body"),
        ("calendar freebusy query", {}, "requires `timeMin/timeMax/items`"),
        ("drive files get", {}, "requires `fileId`"),
        ("drive files get", {"fileId": "f1", "alt": "media"}, "does not support binary file downloads"),
    ],
)
def test_incomplete_or_unsupported_requests_do_not_contact_google(google_rest, path, params, message):
    calls, _ = google_rest

    result = dispatch(path, params)

    assert calls == []
    assert not result.ok and result.payload is None
    assert message in result.error


def test_unregistered_command_leaves_original_cli_error_to_caller(google_rest):
    calls, _ = google_rest
    assert dispatch("drive files delete", {"fileId": "f1"}) is None
    assert calls == []


def test_argv_ignores_invalid_or_non_object_options_without_losing_other_params():
    assert workspace.split_argv(
        [
            "drive",
            "files",
            "--params",
            "not-json",
            "get",
            "--json",
            '["bad shape"]',
            "--params",
            '{"fileId":"f1","fields":"id"}',
            "--json",
            '{"fields":"name"}',
            "--format",
            "json",
        ]
    ) == (("drive", "files", "get"), {"fileId": "f1", "fields": "name"})


@pytest.mark.parametrize(
    ("path", "params", "reply", "status", "error_text"),
    [
        ("drive files list", {}, httpx.ReadTimeout("deadline exceeded"), None, "network error: deadline exceeded"),
        (
            "gmail users threads trash",
            {"id": "t1"},
            httpx.ConnectTimeout("connect deadline"),
            None,
            "network error: connect deadline",
        ),
        ("drive files list", {}, httpx.Response(403, text="insufficient permissions"), 403, "insufficient permissions"),
        ("drive files list", {}, httpx.Response(200, text="<html>gateway</html>"), 200, "non-JSON response"),
    ],
)
def test_rest_failures_preserve_cause_and_return_no_payload(google_rest, path, params, reply, status, error_text):
    _, replies = google_rest
    replies.append(reply)

    result = dispatch(path, params)

    assert not result.ok and result.via_fallback and result.payload is None
    assert result.http_status == status
    assert error_text in result.error


def test_header_injection_is_rejected_before_sending_mail(google_rest):
    calls, _ = google_rest

    result = dispatch("gmail users messages send", body={"to": "one@example.test\nBcc: other@example.test"})

    assert calls == []
    assert not result.ok
    assert result.payload is None and result.error
