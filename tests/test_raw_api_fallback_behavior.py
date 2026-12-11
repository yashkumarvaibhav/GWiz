import io
import json
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from backend.services import raw_api_fallback as fallback


@pytest.fixture(autouse=True)
def urlopen(monkeypatch):
    calls = []
    replies = []

    def send(request, *, timeout):
        calls.append((request, timeout))
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply)

    for key in (
        "GOOGLE_WORKSPACE_ACCESS_TOKEN",
        "WORKSPACE_ACCESS_TOKEN",
        "WORKSPACE_OAUTH_TOKEN_PATH",
        "WORKSPACE_DATA_MODE",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(fallback.request, "urlopen", send)
    return calls, replies


@pytest.mark.parametrize(
    ("action", "params", "path", "query", "reply", "normalized"),
    [
        (
            "gmail-list-messages",
            {"query": "café + notes", "limit": "4"},
            "/gmail/v1/users/me/messages",
            {"q": ["café + notes"], "maxResults": ["4"]},
            {"messages": [{"id": "m1", "threadId": "t1", "labelIds": ["INBOX"]}]},
            [{"id": "m1", "thread_id": "t1", "snippet": "", "internal_date": "", "label_ids": ["INBOX"]}],
        ),
        (
            "gmail-get-message",
            {"message_id": "m/1"},
            "/gmail/v1/users/me/messages/m%2F1",
            {"format": ["metadata"], "metadataHeaders": ["From", "Subject", "To"]},
            {
                "id": "m1",
                "threadId": "t1",
                "snippet": "Preview",
                "payload": {
                    "headers": [
                        {"name": "SuBJeCt", "value": "Status"},
                        {"name": "FROM", "value": "owner@example.test"},
                        None,
                    ]
                },
            },
            {
                "id": "m1",
                "thread_id": "t1",
                "snippet": "Preview",
                "subject": "Status",
                "from": "owner@example.test",
                "to": "",
            },
        ),
        (
            "calendar-list-events",
            {"calendar": "team/ops", "time_min": "2026-12-11T09:00:00+05:30", "time_max": "2026-12-12T09:00:00+05:30"},
            "/calendar/v3/calendars/team%2Fops/events",
            {
                "timeMin": ["2026-12-11T09:00:00+05:30"],
                "timeMax": ["2026-12-12T09:00:00+05:30"],
                "maxResults": ["10"],
                "singleEvents": ["true"],
                "orderBy": ["startTime"],
            },
            {
                "items": [
                    {"id": "e1", "summary": "Holiday", "start": {"date": "2026-12-11"}, "end": {"date": "2026-12-12"}}
                ]
            },
            [{"id": "e1", "title": "Holiday", "start": "2026-12-11", "end": "2026-12-12"}],
        ),
        (
            "docs-get-document",
            {"document_id": "doc/1"},
            "/v1/documents/doc%2F1",
            {},
            {
                "documentId": "doc/1",
                "title": "Agenda",
                "body": {
                    "content": [
                        {"sectionBreak": {}},
                        {
                            "paragraph": {
                                "elements": [
                                    {"textRun": {"content": " First item\n"}},
                                    {"inlineObjectElement": {}},
                                    {"textRun": {"content": "Next item\n"}},
                                ]
                            }
                        },
                    ]
                },
            },
            {"document_id": "doc/1", "title": "Agenda", "content": "First item Next item"},
        ),
    ],
)
def test_legacy_reads_encode_parameters_and_normalize_google_payloads(
    urlopen, action, params, path, query, reply, normalized
):
    calls, replies = urlopen
    replies.append(json.dumps(reply).encode())
    client = fallback.RawWorkspaceAPIClient("fake-explicit-token", timeout_seconds=4)

    result = client.handle(action, params)

    [(request, timeout)] = calls
    assert (request.method, request.data, timeout) == ("GET", None, 4)
    assert request.get_header("Authorization") == "Bearer fake-explicit-token"
    url = urlsplit(request.full_url)
    assert (url.path, parse_qs(url.query)) == (path, query)
    assert result.success and result.execution_layer == "api"
    assert json.loads(result.stdout) == reply
    assert result.parsed_payload == normalized


def test_calendar_reminder_uses_its_requested_time_and_returns_event_link(urlopen):
    calls, replies = urlopen
    at = "2026-12-11T10:00:00+05:30"
    link = "https://calendar.google.com/calendar/event?eid=demo"
    replies.append(
        json.dumps(
            {
                "id": "evt",
                "summary": "Call dentist",
                "htmlLink": link,
                "start": {"dateTime": at},
                "end": {"dateTime": at},
            }
        ).encode()
    )

    result = fallback.RawWorkspaceAPIClient("fake-token").handle(
        "calendar-create-reminder", {"title": "Call dentist", "reminder_at": at}
    )

    [(request, _)] = calls
    assert request.method == "POST"
    assert urlsplit(request.full_url).path == "/calendar/v3/calendars/primary/events"
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data) == {"summary": "Call dentist", "start": {"dateTime": at}, "end": {"dateTime": at}}
    assert result.success
    assert result.parsed_payload == {"id": "evt", "title": "Call dentist", "start": at, "end": at, "html_link": link}


def test_legacy_send_normalizes_message_receipt(urlopen):
    calls, replies = urlopen
    replies.append(b'{"id":"m2","threadId":"t1","labelIds":["SENT"]}')

    result = fallback.RawWorkspaceAPIClient("fake-token").handle(
        "gmail-send-message", {"to": "reader@example.test", "body": "Approved", "thread_id": "t1"}
    )

    [(request, _)] = calls
    assert request.method == "POST" and request.full_url.endswith("/messages/send")
    assert json.loads(request.data)["threadId"] == "t1"
    assert result.success
    assert result.parsed_payload == {"id": "m2", "thread_id": "t1", "label_ids": ["SENT"]}


@pytest.mark.parametrize(
    ("reply", "category", "detail"),
    [
        (
            HTTPError("https://gmail.googleapis.com", 403, "Forbidden", {}, io.BytesIO(b"missing scope")),
            "http_error",
            "missing scope",
        ),
        (URLError(TimeoutError("read deadline")), "network_error", "read deadline"),
        (TimeoutError("read deadline"), "network_error", "read deadline"),
        (b"<html>bad gateway</html>", "serialization_error", "Expecting value"),
        (b'[{"id":"m1"}]', "serialization_error", "Expected a JSON object"),
    ],
)
def test_live_mode_preserves_failed_google_result(urlopen, monkeypatch, reply, category, detail):
    calls, replies = urlopen
    replies.append(reply)
    monkeypatch.setenv("WORKSPACE_DATA_MODE", "live")
    router = fallback.WorkspaceFallbackRouter(fallback.RawWorkspaceAPIClient("fake-token"))

    result = router.handle("gmail-list-messages", {})

    assert len(calls) == 1
    assert not result.success and result.execution_layer == "api"
    assert result.error_category == category and detail in result.stderr
    assert result.parsed_payload is None


@pytest.mark.parametrize(("mode", "layer", "call_count"), [("mock", "mock", 0), ("hybrid", "api", 1)])
def test_router_only_uses_mock_when_policy_allows_it(urlopen, monkeypatch, mode, layer, call_count):
    calls, replies = urlopen
    replies.append(b'{"messages":[]}')
    monkeypatch.setenv("WORKSPACE_DATA_MODE", mode)
    monkeypatch.setenv("GOOGLE_WORKSPACE_ACCESS_TOKEN", "fake-env-token")
    monkeypatch.setenv("WORKSPACE_ACCESS_TOKEN", "unused-fake-token")

    action = "calendar-create-reminder" if mode == "mock" else "gmail-list-messages"
    result = fallback.WorkspaceFallbackRouter().handle(
        action, {"title": "Call dentist", "reminder_at": "2026-12-11T10:00:00Z"} if mode == "mock" else {}
    )

    assert result.success and result.execution_layer == layer
    assert len(calls) == call_count
    if mode == "hybrid":
        assert calls[0][0].get_header("Authorization") == "Bearer fake-env-token"
        assert result.parsed_payload == []
    else:
        assert result.stderr == "Running in mock mode."
        assert result.parsed_payload["title"] == "Call dentist"


def test_hybrid_router_can_fall_back_after_a_bare_timeout(urlopen, monkeypatch):
    calls, replies = urlopen
    replies.append(TimeoutError("read deadline"))
    monkeypatch.setenv("WORKSPACE_DATA_MODE", "hybrid")
    router = fallback.WorkspaceFallbackRouter(fallback.RawWorkspaceAPIClient("fake-token"))

    result = router.handle("docs-get-document", {"document_id": "doc-1"})

    assert len(calls) == 1
    assert result.success and result.execution_layer == "mock"
    assert result.error_category == "network_error"
    assert "read deadline" in result.stderr and "Falling back to mock mode" in result.stderr
    assert result.parsed_payload["document_id"] == "doc-1"


def test_unsupported_action_keeps_api_error_when_mock_cannot_handle_it(urlopen):
    calls, _ = urlopen
    router = fallback.WorkspaceFallbackRouter(fallback.RawWorkspaceAPIClient("fake-token"))

    result = router.handle("unknown-workspace-action", {})

    assert calls == []
    assert not result.success and result.execution_layer == "api"
    assert result.error_category == "unsupported_action"
