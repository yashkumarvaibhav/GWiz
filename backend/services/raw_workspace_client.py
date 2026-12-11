"""Raw Google Workspace REST client — Layer 2 of the resilience ladder.

When the `gws` CLI is unavailable or fails with a binary/argv error (not an
auth error), this module attempts the same operation against Google's REST
APIs directly using the caller's OAuth access token.

Coverage is intentionally narrow: Gmail, Calendar, and Drive — the highest
traffic services. Other argv shapes return None from `dispatch`, leaving the
caller to surface the original CLI error rather than silently masking it.

Design notes
- Dispatcher pattern: argv path tokens (everything except `--params`,
  `--json`, `--format`) map to a handler.
- Handlers return `SourcedResult`; `source="rest_fallback"` flows up to the
  chat UI as a `via_fallback` marker so the user always knows which layer
  produced the data.
- This module never returns mock data. Demo data lives behind the explicit
  `WORKSPACE_DEMO_MODE` flag (see config.py) — never silent.
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Literal
from collections.abc import Callable

import httpx

ResultSource = Literal["cli", "rest_fallback", "demo"]


@dataclass
class SourcedResult:
    source: ResultSource
    payload: Any
    error: str | None = None
    http_status: int | None = None

    @property
    def via_fallback(self) -> bool:
        return self.source == "rest_fallback"

    @property
    def via_demo(self) -> bool:
        return self.source == "demo"

    @property
    def ok(self) -> bool:
        return self.error is None


Handler = Callable[[tuple[str, ...], dict[str, Any], str], SourcedResult]


_HANDLERS: dict[tuple[str, ...], Handler] = {}


def register(path: tuple[str, ...], handler: Handler) -> None:
    _HANDLERS[path] = handler


def supported_paths() -> list[tuple[str, ...]]:
    return list(_HANDLERS.keys())


def split_argv(argv: list[str]) -> tuple[tuple[str, ...], dict[str, Any]]:
    """Split a gws argv into (path tokens, merged params dict).

    `--params <json>` (query/path parameters) and `--json <json>` (request body)
    are both consumed and merged into one dict; handlers decide which fields
    map to URL vs body based on the API spec. `--format <value>` is dropped.
    """
    path: list[str] = []
    params: dict[str, Any] = {}
    i = 0
    while i < len(argv):
        token = argv[i]
        if token in ("--params", "--json") and i + 1 < len(argv):
            try:
                parsed = json.loads(argv[i + 1])
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                params.update(parsed)
            i += 2
            continue
        if token == "--format" and i + 1 < len(argv):  # noqa: S105  CLI argument flag.
            i += 2
            continue
        path.append(token)
        i += 1
    return tuple(path), params


def dispatch(argv: list[str], access_token: str) -> SourcedResult | None:
    """Look up a handler for `argv` and run it.

    Returns None if no handler is registered for this argv shape — caller
    should then surface the original CLI error so the user sees the real
    failure rather than fake success.
    """
    path, params = split_argv(argv)
    handler = _HANDLERS.get(path)
    if handler is None:
        return None
    try:
        return handler(path, params, access_token)
    except Exception as exc:
        return SourcedResult(source="rest_fallback", payload=None, error=str(exc))


_HTTP_TIMEOUT = httpx.Timeout(15.0, connect=5.0)


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


def _result_from_response(response: httpx.Response) -> SourcedResult:
    status = response.status_code
    if status >= 400:
        snippet = response.text[:240] if response.text else ""
        return SourcedResult(
            source="rest_fallback",
            payload=None,
            error=f"{status} {response.reason_phrase}: {snippet}".strip(),
            http_status=status,
        )
    try:
        payload = response.json() if response.content else {}
    except json.JSONDecodeError:
        return SourcedResult(
            source="rest_fallback",
            payload=None,
            error=f"non-JSON response from Google API ({status})",
            http_status=status,
        )
    return SourcedResult(source="rest_fallback", payload=payload, http_status=status)


def _http_get(url: str, *, token: str, params: dict[str, Any] | None = None) -> SourcedResult:
    try:
        response = httpx.get(
            url,
            headers=_auth_headers(token),
            params=params or {},
            timeout=_HTTP_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        return SourcedResult(source="rest_fallback", payload=None, error=f"network error: {exc}")
    return _result_from_response(response)


def _http_post(url: str, *, token: str, json_body: dict[str, Any]) -> SourcedResult:
    try:
        response = httpx.post(
            url,
            headers=_auth_headers(token),
            json=json_body,
            timeout=_HTTP_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        return SourcedResult(source="rest_fallback", payload=None, error=f"network error: {exc}")
    return _result_from_response(response)


def _missing_param(name: str, op: str) -> SourcedResult:
    return SourcedResult(
        source="rest_fallback",
        payload=None,
        error=f"REST fallback for {op} requires `{name}` in params",
    )


def _addr_list(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if v)
    return str(value)


# ---------------------------------------------------------------------------
# Gmail handlers
# https://developers.google.com/gmail/api/reference/rest
# ---------------------------------------------------------------------------

_GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"


def _gmail_messages_list(_path, params, token) -> SourcedResult:
    return _http_get(f"{_GMAIL_BASE}/messages", token=token, params=params)


def _gmail_messages_get(_path, params, token) -> SourcedResult:
    message_id = params.pop("id", None)
    if not message_id:
        return _missing_param("id", "gmail.messages.get")
    return _http_get(f"{_GMAIL_BASE}/messages/{message_id}", token=token, params=params)


def _gmail_threads_list(_path, params, token) -> SourcedResult:
    return _http_get(f"{_GMAIL_BASE}/threads", token=token, params=params)


def _gmail_threads_get(_path, params, token) -> SourcedResult:
    thread_id = params.pop("id", None)
    if not thread_id:
        return _missing_param("id", "gmail.threads.get")
    return _http_get(f"{_GMAIL_BASE}/threads/{thread_id}", token=token, params=params)


def _gmail_messages_send(_path, params, token) -> SourcedResult:
    """Accept either a pre-encoded `{raw, threadId?}` or build a MIME message
    from `{to, cc?, bcc?, subject?, body?, threadId?}`. Matches the gws CLI's
    shorthand so the model doesn't need to base64-encode itself."""
    body: dict[str, Any] = {}
    if "raw" in params:
        body["raw"] = params["raw"]
    elif "to" in params:
        msg = EmailMessage()
        msg["To"] = _addr_list(params["to"])
        if "cc" in params:
            msg["Cc"] = _addr_list(params["cc"])
        if "bcc" in params:
            msg["Bcc"] = _addr_list(params["bcc"])
        if "subject" in params:
            msg["Subject"] = str(params["subject"])
        msg.set_content(str(params.get("body", "")))
        body["raw"] = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii").rstrip("=")
    else:
        return _missing_param("raw or to", "gmail.messages.send")
    if "threadId" in params:
        body["threadId"] = params["threadId"]
    return _http_post(f"{_GMAIL_BASE}/messages/send", token=token, json_body=body)


def _gmail_threads_modify(_path, params, token) -> SourcedResult:
    thread_id = params.pop("id", None)
    if not thread_id:
        return _missing_param("id", "gmail.threads.modify")
    body = {key: params[key] for key in ("addLabelIds", "removeLabelIds") if key in params}
    return _http_post(f"{_GMAIL_BASE}/threads/{thread_id}/modify", token=token, json_body=body)


def _gmail_threads_trash(_path, params, token) -> SourcedResult:
    thread_id = params.pop("id", None)
    if not thread_id:
        return _missing_param("id", "gmail.threads.trash")
    return _http_post(f"{_GMAIL_BASE}/threads/{thread_id}/trash", token=token, json_body={})


register(("gmail", "users", "messages", "list"), _gmail_messages_list)
register(("gmail", "users", "messages", "get"), _gmail_messages_get)
register(("gmail", "users", "messages", "send"), _gmail_messages_send)
register(("gmail", "users", "threads", "list"), _gmail_threads_list)
register(("gmail", "users", "threads", "get"), _gmail_threads_get)
register(("gmail", "users", "threads", "modify"), _gmail_threads_modify)
register(("gmail", "users", "threads", "trash"), _gmail_threads_trash)


# ---------------------------------------------------------------------------
# Calendar handlers
# https://developers.google.com/calendar/api/v3/reference
# ---------------------------------------------------------------------------

_CALENDAR_BASE = "https://www.googleapis.com/calendar/v3"


def _calendar_id(params: dict[str, Any]) -> str:
    return str(params.pop("calendarId", "primary"))


def _calendar_events_list(_path, params, token) -> SourcedResult:
    cal_id = _calendar_id(params)
    return _http_get(f"{_CALENDAR_BASE}/calendars/{cal_id}/events", token=token, params=params)


def _calendar_events_get(_path, params, token) -> SourcedResult:
    cal_id = _calendar_id(params)
    event_id = params.pop("eventId", None) or params.pop("id", None)
    if not event_id:
        return _missing_param("eventId", "calendar.events.get")
    return _http_get(f"{_CALENDAR_BASE}/calendars/{cal_id}/events/{event_id}", token=token, params=params)


def _calendar_events_insert(_path, params, token) -> SourcedResult:
    cal_id = _calendar_id(params)
    # `sendUpdates` is a query param; everything else is body.
    query: dict[str, Any] = {}
    for key in ("sendUpdates", "conferenceDataVersion", "supportsAttachments"):
        if key in params:
            query[key] = params.pop(key)
    if not params:
        return _missing_param("event body (start/end/summary)", "calendar.events.insert")
    url = f"{_CALENDAR_BASE}/calendars/{cal_id}/events"
    # httpx.post doesn't expose `params=` alongside `json=` in our helper, so
    # encode them into the URL ourselves.
    if query:
        qs = "&".join(f"{k}={v}" for k, v in query.items())
        url = f"{url}?{qs}"
    return _http_post(url, token=token, json_body=params)


def _calendar_freebusy_query(_path, params, token) -> SourcedResult:
    if not params:
        return _missing_param("timeMin/timeMax/items", "calendar.freebusy.query")
    return _http_post(f"{_CALENDAR_BASE}/freeBusy", token=token, json_body=params)


def _calendar_list(_path, params, token) -> SourcedResult:
    return _http_get(f"{_CALENDAR_BASE}/users/me/calendarList", token=token, params=params)


register(("calendar", "events", "list"), _calendar_events_list)
register(("calendar", "events", "get"), _calendar_events_get)
register(("calendar", "events", "insert"), _calendar_events_insert)
register(("calendar", "freebusy", "query"), _calendar_freebusy_query)
register(("calendar", "calendarList", "list"), _calendar_list)


# ---------------------------------------------------------------------------
# Drive handlers
# https://developers.google.com/drive/api/v3/reference
# ---------------------------------------------------------------------------

_DRIVE_BASE = "https://www.googleapis.com/drive/v3"

# A reasonable default field set for list/get when caller doesn't specify.
# Without this Drive returns a minimal projection that's useless for chat
# display (id, name only). The full list matches what panels.py already
# requests for Drive panel rows.
_DRIVE_FILE_FIELDS = (
    "id,name,mimeType,modifiedTime,size,iconLink,thumbnailLink,webViewLink,"
    "webContentLink,parents,owners(displayName,emailAddress),trashed,starred,shared"
)


def _drive_files_list(_path, params, token) -> SourcedResult:
    params.setdefault("fields", f"files({_DRIVE_FILE_FIELDS}),nextPageToken")
    return _http_get(f"{_DRIVE_BASE}/files", token=token, params=params)


def _drive_files_get(_path, params, token) -> SourcedResult:
    file_id = params.pop("fileId", None) or params.pop("id", None)
    if not file_id:
        return _missing_param("fileId", "drive.files.get")
    if params.get("alt") == "media":
        # Binary download — REST fallback can't surface that as JSON.
        # Caller (the LLM) should ask for metadata only, or fall back to
        # the CLI which streams the bytes to disk.
        return SourcedResult(
            source="rest_fallback",
            payload=None,
            error="REST fallback does not support binary file downloads (alt=media); use the CLI or omit alt",
        )
    params.setdefault("fields", _DRIVE_FILE_FIELDS)
    return _http_get(f"{_DRIVE_BASE}/files/{file_id}", token=token, params=params)


register(("drive", "files", "list"), _drive_files_list)
register(("drive", "files", "get"), _drive_files_get)
