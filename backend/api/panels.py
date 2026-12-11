from __future__ import annotations

import base64
import html
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any
from collections.abc import Mapping
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status

from backend.chat_engine import _current_access_token, _is_auth_error, gws_exec
from backend.dependencies import CurrentUser, get_current_user
from backend.persistence.db import get_user_identity
from backend.services.gws import execute_workspace_argv
from backend.services.google_oauth import WorkspaceReconnectRequired
from backend.models.schemas import (
    CalendarEventAttendee,
    CalendarEventCreateRequest,
    CalendarEventDetail,
    CalendarEventListResponse,
    CalendarEventRespondRequest,
    CalendarEventSummary,
    CalendarListEntry,
    CalendarListResponse,
    ChatMessageItem,
    ChatMessageSendRequest,
    ChatSpaceMember,
    ChatSpaceMessagesResponse,
    ContactCreateRequest,
    DriveFileDetail,
    DriveAboutResponse,
    DriveFileListResponse,
    DriveFolderCreateRequest,
    DriveFileSummary,
    DriveOwner,
    EditorFileCreateRequest,
    GenericPanelCollection,
    GenericPanelColumn,
    GenericPanelConfigResponse,
    GenericPanelDetailResponse,
    GenericPanelListResponse,
    GmailAttachment,
    GmailSendRequest,
    GmailSendResponse,
    GmailThreadDetail,
    GmailThreadListResponse,
    GmailThreadMessage,
    GmailThreadModifyRequest,
    GmailThreadSummary,
    TaskCreateRequest,
    TaskListCreateRequest,
    TaskStatusRequest,
)


router = APIRouter(prefix="/panels", tags=["panels"])


DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"
GOOGLE_DOC_MIME = "application/vnd.google-apps.document"
GOOGLE_SHEET_MIME = "application/vnd.google-apps.spreadsheet"
GOOGLE_SLIDES_MIME = "application/vnd.google-apps.presentation"
PEOPLE_LIST_FIELDS = "names,emailAddresses,organizations,phoneNumbers,photos"
PEOPLE_DETAIL_FIELDS = "names,emailAddresses,organizations,phoneNumbers,biographies,photos,addresses,urls"
# otherContacts.list only accepts this restricted readMask.
PEOPLE_OTHER_FIELDS = "names,emailAddresses,phoneNumbers,photos"
_PEOPLE_API_BASE = "https://people.googleapis.com/v1"
_PEOPLE_COLLECTIONS = (
    GenericPanelCollection(id="contacts", label="Contacts"),
    GenericPanelCollection(id="other", label="Other contacts"),
    GenericPanelCollection(id="directory", label="Directory"),
)
GENERIC_DRIVE_PANEL_SPECS: dict[str, dict[str, str]] = {
    "docs": {"mime": GOOGLE_DOC_MIME, "primary_label": "Document", "untitled": "Untitled document"},
    "sheets": {"mime": GOOGLE_SHEET_MIME, "primary_label": "Sheet", "untitled": "Untitled spreadsheet"},
    "slides": {"mime": GOOGLE_SLIDES_MIME, "primary_label": "Presentation", "untitled": "Untitled presentation"},
}


def _clean_text(value: str | None) -> str:
    if not value:
        return ""

    cleaned = html.unescape(value)
    cleaned = re.sub(r"[\u200b-\u200f\ufeff\u034f]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def _clean_multiline(value: str | None) -> str:
    """Like _clean_text but preserves line breaks.

    Classroom post bodies and assignment descriptions carry their structure
    (numbered lists, paragraphs) in newlines; collapsing all whitespace as
    _clean_text does flattens them into one run-on line \u2014 the "no formatting"
    the user saw. Here we collapse only spaces/tabs within a line and cap
    blank-line runs, keeping the author's line structure intact.
    """
    if not value:
        return ""
    cleaned = html.unescape(value)
    cleaned = re.sub(r"[\u200b-\u200f\ufeff\u034f]+", " ", cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _header_map(message: Mapping[str, Any]) -> dict[str, str]:
    payload = message.get("payload") or {}
    headers = payload.get("headers") or []
    mapped: dict[str, str] = {}
    for header in headers:
        if not isinstance(header, Mapping):
            continue
        name = header.get("name")
        value = header.get("value")
        if name and value:
            mapped[str(name).lower()] = str(value)
    return mapped


def _part_headers(part: Mapping[str, Any]) -> dict[str, str]:
    headers = part.get("headers") or []
    mapped: dict[str, str] = {}
    for header in headers:
        if not isinstance(header, Mapping):
            continue
        name = header.get("name")
        value = header.get("value")
        if name and value:
            mapped[str(name).lower()] = str(value)
    return mapped


def _decode_base64url(data: str) -> str:
    if not data:
        return ""

    padded = data + "=" * (-len(data) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded)
    except Exception:
        return ""

    return decoded.decode("utf-8", errors="replace")


def _strip_html(value: str) -> str:
    without_scripts = re.sub(r"(?is)<(script|style).*?>.*?</\\1>", " ", value)
    with_breaks = re.sub(r"(?i)<br\\s*/?>", "\n", without_scripts)
    with_paragraphs = re.sub(r"(?i)</p\\s*>", "\n\n", with_breaks)
    without_tags = re.sub(r"(?s)<.*?>", " ", with_paragraphs)
    return _clean_text(without_tags)


def _find_body_text(part: Mapping[str, Any], mime_type: str) -> str:
    current_mime = _clean_text(str(part.get("mimeType") or "")).lower()
    if current_mime == mime_type:
        body = part.get("body") or {}
        data = body.get("data") if isinstance(body, Mapping) else None
        if isinstance(data, str):
            decoded = _decode_base64url(data)
            return decoded if mime_type == "text/html" else _clean_text(decoded)

    parts = part.get("parts") or []
    for child in parts:
        if not isinstance(child, Mapping):
            continue
        nested = _find_body_text(child, mime_type)
        if nested:
            return nested

    return ""


def _extract_message_body(message: Mapping[str, Any]) -> str:
    payload = message.get("payload") or {}
    if not isinstance(payload, Mapping):
        return ""

    plain_text = _find_body_text(payload, "text/plain")
    if plain_text:
        return plain_text

    html_text = _find_body_text(payload, "text/html")
    if html_text:
        return _strip_html(html_text)

    body = payload.get("body") or {}
    data = body.get("data") if isinstance(body, Mapping) else None
    if isinstance(data, str):
        return _clean_text(_decode_base64url(data))

    return ""


def _fetch_attachment_data(user_id: str, message_id: str, attachment_id: str) -> str | None:
    if not user_id or not message_id or not attachment_id:
        return None

    try:
        payload = _run_panel_gws(
            user_id,
            [
                "gmail",
                "users",
                "messages",
                "attachments",
                "get",
                "--params",
                json.dumps({"userId": "me", "messageId": message_id, "id": attachment_id}),
            ],
        )
    except HTTPException:
        return None

    data = payload.get("data")
    return str(data) if data else None


def _attachment_url(message_id: str, attachment_id: str, mime_type: str, filename: str = "") -> str:
    suffix = f"?mime={quote(mime_type, safe='')}"
    if filename:
        suffix += f"&filename={quote(filename, safe='')}"
    return f"/panels/gmail/messages/{quote(message_id, safe='')}/attachments/{quote(attachment_id, safe='')}{suffix}"


def _collect_inline_attachments(
    message_id: str,
    part: Mapping[str, Any],
    attachments: dict[str, str],
) -> None:
    """Map content-id → same-origin URL (or data: URI when the bytes are
    already in the payload). Never fetches attachment bytes here — the
    browser loads them lazily through the attachment endpoint, which keeps
    thread opens down to a single gws call."""
    current_mime = _clean_text(str(part.get("mimeType") or "")).lower()
    headers = _part_headers(part)
    body = part.get("body") or {}
    data = body.get("data") if isinstance(body, Mapping) else None
    attachment_id = body.get("attachmentId") if isinstance(body, Mapping) else None
    content_id = _clean_text(headers.get("content-id")).strip("<>")

    if content_id and current_mime.startswith("image/"):
        # Gmail's body.data is base64url; data: URIs need standard base64.
        # SVG always goes through the attachment endpoint instead — the
        # frontend strips data:image/svg (scriptable), but <img> pointing at
        # the endpoint renders it script-free.
        if isinstance(data, str) and data and current_mime != "image/svg+xml":
            decoded = _decode_base64url_bytes(data)
            if decoded is not None:
                encoded = base64.b64encode(decoded).decode("ascii")
                attachments[content_id] = f"data:{current_mime};base64,{encoded}"
            elif attachment_id:
                attachments[content_id] = _attachment_url(message_id, str(attachment_id), current_mime)
        elif attachment_id:
            attachments[content_id] = _attachment_url(message_id, str(attachment_id), current_mime)

    for child in part.get("parts") or []:
        if isinstance(child, Mapping):
            _collect_inline_attachments(message_id, child, attachments)


def _replace_cid_sources(html_body: str, attachments: Mapping[str, str]) -> str:
    if not attachments:
        return html_body

    def replace(match: re.Match[str]) -> str:
        cid = _clean_text(match.group(1)).strip("<>")
        return attachments.get(cid, match.group(0))

    return re.sub(r"cid:([^\"'>]+)", replace, html_body, flags=re.IGNORECASE)


def _extract_message_html(message: Mapping[str, Any]) -> str | None:
    payload = message.get("payload") or {}
    if not isinstance(payload, Mapping):
        return None

    html_text = _find_body_text(payload, "text/html")
    if not html_text:
        return None

    attachments: dict[str, str] = {}
    _collect_inline_attachments(str(message.get("id") or ""), payload, attachments)
    return _replace_cid_sources(html_text, attachments)


def _collect_attachment_meta(part: Mapping[str, Any], out: list[GmailAttachment]) -> None:
    filename = _clean_text(str(part.get("filename") or ""))
    body = part.get("body") or {}
    attachment_id = body.get("attachmentId") if isinstance(body, Mapping) else None
    size = body.get("size") if isinstance(body, Mapping) else None
    headers = _part_headers(part)
    content_id = _clean_text(headers.get("content-id"))
    disposition = _clean_text(headers.get("content-disposition")).lower()

    if filename and attachment_id:
        out.append(
            GmailAttachment(
                id=str(attachment_id),
                filename=filename,
                mime_type=_clean_text(str(part.get("mimeType") or "")).lower(),
                size_bytes=int(size) if isinstance(size, int) else None,
                inline=bool(content_id) and not disposition.startswith("attachment"),
            )
        )

    for child in part.get("parts") or []:
        if isinstance(child, Mapping):
            _collect_attachment_meta(child, out)


def _panel_payload_or_raise(exit_code: int, result_json: Any) -> dict[str, Any]:
    if exit_code != 0:
        detail = "Unable to load Workspace panel data."
        status_code = status.HTTP_502_BAD_GATEWAY

        if isinstance(result_json, dict):
            error_payload = result_json.get("error")
            if isinstance(error_payload, Mapping):
                error_code = error_payload.get("code")
                if isinstance(error_code, int) and 400 <= error_code <= 599:
                    status_code = error_code

                detail = (
                    _clean_text(str(error_payload.get("message") or ""))
                    or _clean_text(str(error_payload.get("status") or ""))
                    or detail
                )
            else:
                detail = (
                    _clean_text(str(result_json.get("stderr") or ""))
                    or _clean_text(str(result_json.get("raw") or ""))
                    or detail
                )

        if status_code == status.HTTP_403_FORBIDDEN and "scope" in detail.lower():
            detail = f"{detail} Grant the required Google Workspace access and retry."

        raise HTTPException(status_code=status_code, detail=detail)

    if not isinstance(result_json, dict):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Unable to load Workspace panel data.")

    return result_json


def _run_panel_gws(user_id: str, argv: list[str]) -> dict[str, Any]:
    try:
        execution = gws_exec(argv, user_id)
    except WorkspaceReconnectRequired:
        raise
    except Exception as exc:
        message = _clean_text(str(exc)) or "Unable to load Workspace panel data."
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=message) from exc

    return _panel_payload_or_raise(execution.exit_code, execution.result_json)


def _run_panel_gws_with_token(argv: list[str], access_token: str | None) -> dict[str, Any]:
    """Read-only panel call with a caller-provided token. Used by fan-out
    reads so a page of parallel calls shares one token read instead of
    re-reading (and potentially race-refreshing) it per call."""
    try:
        outcome = execute_workspace_argv(argv, access_token)
    except Exception as exc:
        message = _clean_text(str(exc)) or "Unable to load Workspace panel data."
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=message) from exc

    result_json = outcome.payload
    if result_json is None and outcome.stderr.strip():
        result_json = {"stderr": outcome.stderr.strip()}
    return _panel_payload_or_raise(outcome.exit_code, result_json)


def _run_panel_gws_mutation(user_id: str, argv: list[str]) -> dict[str, Any]:
    """Execute a write argv for the Gmail panel.

    These mutations are human-initiated — the user typed the recipients or
    clicked star/archive in a Gmail-shaped UI — so they bypass the chat
    confirmation gate (which guards LLM-initiated writes) and run straight
    through the execution ladder, mirroring gws_exec's auth retry.
    """
    try:
        outcome = execute_workspace_argv(argv, _current_access_token(user_id))
        if outcome.exit_code != 0 and _is_auth_error(outcome.payload, outcome.stderr):
            outcome = execute_workspace_argv(argv, _current_access_token(user_id))
    except WorkspaceReconnectRequired:
        raise
    except Exception as exc:
        message = _clean_text(str(exc)) or "Unable to complete the Gmail action."
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=message) from exc

    result_json = outcome.payload
    if result_json is None and outcome.stderr.strip():
        result_json = {"stderr": outcome.stderr.strip()}
    return _panel_payload_or_raise(outcome.exit_code, result_json)


# ---------------------------------------------------------------------------
# Small TTL cache for panel reads. Every gws call spawns a subprocess plus a
# Google API round trip, so revisiting a mailbox or reopening a thread was
# paying the full cost again. Panel data tolerates short staleness (cf.
# PANEL_SNAPSHOT_MAX_AGE_SECONDS); the UI's Refresh button bypasses via
# ?refresh=1. Attachment bytes are immutable, so they use a longer TTL.
# ---------------------------------------------------------------------------

_PANEL_CACHE_TTL_SECONDS = 45.0
_PANEL_CACHE_MAX_ENTRIES = 256
# Entries carry their own TTL (stored_at, ttl, value) so long-lived items
# like attachment bytes aren't purged by the short default during eviction.
_panel_cache: dict[tuple[Any, ...], tuple[float, float, Any]] = {}
_panel_cache_lock = threading.Lock()


def _panel_cache_get(key: tuple[Any, ...]) -> Any | None:
    now = time.monotonic()
    with _panel_cache_lock:
        entry = _panel_cache.get(key)
        if entry is None:
            return None
        stored_at, ttl, value = entry
        if now - stored_at > ttl:
            _panel_cache.pop(key, None)
            return None
        return value


def invalidate_gmail_cache(user_id: str, *, include_attachments: bool = False) -> None:
    """Drop a user's cached Gmail lists/threads after any mutation so the
    next read reflects the change. Account deletion also drops attachment bytes."""
    kinds = ("gmail_list", "gmail_thread", "gmail_attachment") if include_attachments else ("gmail_list", "gmail_thread")
    with _panel_cache_lock:
        stale_keys = [
            key
            for key in _panel_cache
            if key[0] in kinds and key[1] == user_id
        ]
        for key in stale_keys:
            _panel_cache.pop(key, None)


def _panel_cache_put(key: tuple[Any, ...], value: Any, ttl: float = _PANEL_CACHE_TTL_SECONDS) -> None:
    now = time.monotonic()
    with _panel_cache_lock:
        # A request started before account deletion may finish after it.
        if get_user_identity(key[1]) is None:
            return
        if len(_panel_cache) >= _PANEL_CACHE_MAX_ENTRIES:
            expired = [
                cache_key
                for cache_key, (stored_at, entry_ttl, _) in _panel_cache.items()
                if now - stored_at > entry_ttl
            ]
            for cache_key in expired:
                _panel_cache.pop(cache_key, None)
            while len(_panel_cache) >= _PANEL_CACHE_MAX_ENTRIES:
                oldest_key = min(_panel_cache.items(), key=lambda item: item[1][0])[0]
                _panel_cache.pop(oldest_key, None)
        _panel_cache[key] = (now, ttl, value)


def _default_calendar_range() -> tuple[str, str]:
    range_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    range_end = range_start + timedelta(days=7)
    return range_start.isoformat(), range_end.isoformat()


def _normalize_calendar_range(value: str | None, fallback: str) -> str:
    if not value:
        return fallback

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return fallback

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)

    return parsed.astimezone(UTC).isoformat()


def _calendar_datetime_value(value: Any) -> tuple[str | None, bool]:
    if not isinstance(value, Mapping):
        return None, False

    if value.get("dateTime"):
        return str(value["dateTime"]), False
    if value.get("date"):
        return str(value["date"]), True

    return None, False


def _calendar_conference_info(event: Mapping[str, Any]) -> tuple[str | None, str | None]:
    conference_data = event.get("conferenceData") or {}
    if not isinstance(conference_data, Mapping):
        return None, None

    solution = conference_data.get("conferenceSolution") or {}
    label = None
    if isinstance(solution, Mapping):
        label = _clean_text(str(solution.get("name") or "")) or None

    entry_points = conference_data.get("entryPoints") or []
    if not isinstance(entry_points, list):
        return label, None

    for entry_point in entry_points:
        if not isinstance(entry_point, Mapping):
            continue
        uri = _clean_text(str(entry_point.get("uri") or "")) or None
        if uri:
            return label, uri

    return label, None


def _calendar_attendee(attendee: Mapping[str, Any]) -> CalendarEventAttendee:
    return CalendarEventAttendee(
        email=_clean_text(str(attendee.get("email") or "")) or None,
        name=_clean_text(str(attendee.get("displayName") or "")) or None,
        response_status=_clean_text(str(attendee.get("responseStatus") or "")) or None,
        organizer=bool(attendee.get("organizer")),
        self=bool(attendee.get("self")),
    )


def _calendar_event_summary(calendar_id: str, event: Mapping[str, Any]) -> CalendarEventSummary:
    start, is_all_day = _calendar_datetime_value(event.get("start"))
    end, _ = _calendar_datetime_value(event.get("end"))
    conference_label, hangout_link = _calendar_conference_info(event)
    attendees = event.get("attendees") or []

    return CalendarEventSummary(
        id=str(event.get("id") or ""),
        calendar_id=calendar_id,
        title=_clean_text(str(event.get("summary") or "")) or "(untitled event)",
        start=start or "",
        end=end,
        is_all_day=is_all_day,
        location=_clean_text(str(event.get("location") or "")) or None,
        hangout_link=_clean_text(str(event.get("hangoutLink") or "")) or hangout_link,
        conference_label=conference_label,
        attendee_count=len(attendees) if isinstance(attendees, list) else 0,
        status=_clean_text(str(event.get("status") or "")) or None,
        event_type=_clean_text(str(event.get("eventType") or "")) or None,
    )


def _calendar_event_detail(calendar_id: str, event: Mapping[str, Any]) -> CalendarEventDetail:
    start, is_all_day = _calendar_datetime_value(event.get("start"))
    end, _ = _calendar_datetime_value(event.get("end"))
    conference_label, conference_uri = _calendar_conference_info(event)
    attendees_payload = event.get("attendees") or []
    attendees = [
        _calendar_attendee(attendee)
        for attendee in attendees_payload
        if isinstance(attendee, Mapping)
    ]
    organizer_payload = event.get("organizer") or {}
    organizer = _calendar_attendee(organizer_payload) if isinstance(organizer_payload, Mapping) else None
    description = _clean_text(_strip_html(str(event.get("description") or "")))
    recurrence = [str(item) for item in event.get("recurrence") or [] if isinstance(item, str)]

    return CalendarEventDetail(
        id=str(event.get("id") or ""),
        calendar_id=calendar_id,
        title=_clean_text(str(event.get("summary") or "")) or "(untitled event)",
        description=description,
        start=start or "",
        end=end,
        is_all_day=is_all_day,
        location=_clean_text(str(event.get("location") or "")) or None,
        html_link=_clean_text(str(event.get("htmlLink") or "")) or None,
        hangout_link=_clean_text(str(event.get("hangoutLink") or "")) or conference_uri,
        conference_label=conference_label,
        attendee_count=len(attendees),
        status=_clean_text(str(event.get("status") or "")) or None,
        event_type=_clean_text(str(event.get("eventType") or "")) or None,
        recurrence=recurrence,
        attendees=attendees,
        organizer=organizer,
    )


def _thread_summary(thread: Mapping[str, Any], fallback_snippet: str = "") -> GmailThreadSummary:
    messages = thread.get("messages") or []
    first_message = messages[0] if messages else {}
    latest_message = messages[-1] if messages else {}
    first_headers = _header_map(first_message) if isinstance(first_message, Mapping) else {}
    latest_headers = _header_map(latest_message) if isinstance(latest_message, Mapping) else {}

    subject = _clean_text(first_headers.get("subject") or latest_headers.get("subject")) or "(no subject)"
    sender = _clean_text(latest_headers.get("from") or first_headers.get("from")) or "Unknown sender"
    date = _clean_text(latest_headers.get("date") or first_headers.get("date")) or None
    snippet = _clean_text(str(thread.get("snippet") or "")) or _clean_text(
        str(latest_message.get("snippet") or fallback_snippet)
    )

    participants: list[str] = []
    unread = False
    starred = False
    for message in messages:
        if not isinstance(message, Mapping):
            continue
        headers = _header_map(message)
        participant = _clean_text(headers.get("from"))
        if participant and participant not in participants:
            participants.append(participant)
        label_ids = message.get("labelIds") or []
        if isinstance(label_ids, list) and "UNREAD" in label_ids:
            unread = True
        if isinstance(label_ids, list) and "STARRED" in label_ids:
            starred = True

    return GmailThreadSummary(
        id=str(thread.get("id") or ""),
        subject=subject,
        sender=sender,
        snippet=snippet or "No preview available.",
        date=date,
        message_count=len(messages),
        unread=unread,
        starred=starred,
        participants=participants,
    )


def _thread_detail(user_id: str, thread: Mapping[str, Any]) -> GmailThreadDetail:
    messages_payload = thread.get("messages") or []
    message_rows: list[GmailThreadMessage] = []
    participants: list[str] = []

    for message in messages_payload:
        if not isinstance(message, Mapping):
            continue
        headers = _header_map(message)
        sender = _clean_text(headers.get("from")) or "Unknown sender"
        if sender not in participants:
            participants.append(sender)
        label_ids = message.get("labelIds") or []
        attachments: list[GmailAttachment] = []
        payload = message.get("payload")
        if isinstance(payload, Mapping):
            _collect_attachment_meta(payload, attachments)
        message_rows.append(
            GmailThreadMessage(
                id=str(message.get("id") or ""),
                sender=sender,
                to=_clean_text(headers.get("to")) or None,
                cc=_clean_text(headers.get("cc")) or None,
                subject=_clean_text(headers.get("subject")) or None,
                date=_clean_text(headers.get("date")) or None,
                snippet=_clean_text(str(message.get("snippet") or "")),
                body=_extract_message_body(message),
                html_body=_extract_message_html(message),
                label_ids=[str(label_id) for label_id in label_ids] if isinstance(label_ids, list) else [],
                attachments=attachments,
                rfc_message_id=_clean_text(headers.get("message-id")) or None,
                references=_clean_text(headers.get("references")) or None,
                reply_to=_clean_text(headers.get("reply-to")) or None,
                list_unsubscribe=_clean_text(headers.get("list-unsubscribe")) or None,
                internal_date=_clean_text(str(message.get("internalDate") or "")) or None,
            )
        )

    subject = message_rows[0].subject if message_rows and message_rows[0].subject else "(no subject)"
    snippet = _clean_text(str(thread.get("snippet") or ""))
    if not snippet and message_rows:
        snippet = message_rows[-1].snippet

    return GmailThreadDetail(
        id=str(thread.get("id") or ""),
        subject=subject,
        snippet=snippet,
        message_count=len(message_rows),
        participants=participants,
        messages=message_rows,
    )


def _drive_owner(owner: Mapping[str, Any]) -> DriveOwner:
    return DriveOwner(
        display_name=_clean_text(str(owner.get("displayName") or "")) or None,
        email=_clean_text(str(owner.get("emailAddress") or "")) or None,
    )


def _drive_size_bytes(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _drive_preview_link(file_id: str, mime_type: str) -> str | None:
    if not file_id or not mime_type or mime_type == DRIVE_FOLDER_MIME:
        return None
    if mime_type == GOOGLE_DOC_MIME:
        return f"https://docs.google.com/document/d/{file_id}/preview"
    if mime_type == GOOGLE_SHEET_MIME:
        return f"https://docs.google.com/spreadsheets/d/{file_id}/preview"
    if mime_type == GOOGLE_SLIDES_MIME:
        return f"https://docs.google.com/presentation/d/{file_id}/preview"
    if mime_type.startswith("application/vnd.google-apps."):
        return None
    return f"https://drive.google.com/file/d/{file_id}/preview"


def _drive_mime_label(mime_type: str) -> str:
    if mime_type == DRIVE_FOLDER_MIME:
        return "Folder"
    if mime_type == GOOGLE_DOC_MIME:
        return "Google Doc"
    if mime_type == GOOGLE_SHEET_MIME:
        return "Google Sheet"
    if mime_type == GOOGLE_SLIDES_MIME:
        return "Google Slides"

    suffix = mime_type.split("/")[-1] if mime_type else "file"
    return suffix.replace("-", " ").replace("+", " ").replace(".", " ").strip() or "File"


def _drive_file_summary(file: Mapping[str, Any]) -> DriveFileSummary:
    file_id = str(file.get("id") or "")
    mime_type = _clean_text(str(file.get("mimeType") or ""))
    owners_payload = file.get("owners") or []
    owners = [owner for owner in owners_payload if isinstance(owner, Mapping)]
    first_owner = _drive_owner(owners[0]) if owners else DriveOwner()
    parent_ids = [str(parent_id) for parent_id in file.get("parents") or [] if isinstance(parent_id, str)]

    return DriveFileSummary(
        id=file_id,
        name=_clean_text(str(file.get("name") or "")) or "(untitled file)",
        mime_type=mime_type,
        modified_time=_clean_text(str(file.get("modifiedTime") or "")) or None,
        size_bytes=_drive_size_bytes(file.get("size")),
        icon_link=_clean_text(str(file.get("iconLink") or "")) or None,
        thumbnail_link=_clean_text(str(file.get("thumbnailLink") or "")) or None,
        web_view_link=_clean_text(str(file.get("webViewLink") or "")) or None,
        preview_link=_drive_preview_link(file_id, mime_type),
        parent_ids=parent_ids,
        owner_name=first_owner.display_name,
        owner_email=first_owner.email,
        is_folder=mime_type == DRIVE_FOLDER_MIME,
        trashed=bool(file.get("trashed")),
        starred=bool(file.get("starred")),
        shared=bool(file.get("shared")),
    )


def _drive_file_detail(file: Mapping[str, Any]) -> DriveFileDetail:
    summary = _drive_file_summary(file)
    owners_payload = file.get("owners") or []
    owners = [_drive_owner(owner) for owner in owners_payload if isinstance(owner, Mapping)]
    export_links_payload = file.get("exportLinks") or {}
    export_links = {
        str(key): str(value)
        for key, value in export_links_payload.items()
        if isinstance(key, str) and isinstance(value, str)
    } if isinstance(export_links_payload, Mapping) else {}

    return DriveFileDetail(
        **summary.model_dump(),
        description=_clean_text(str(file.get("description") or "")),
        created_time=_clean_text(str(file.get("createdTime") or "")) or None,
        drive_id=_clean_text(str(file.get("driveId") or "")) or None,
        file_extension=_clean_text(str(file.get("fileExtension") or "")) or None,
        folder_color_rgb=_clean_text(str(file.get("folderColorRgb") or "")) or None,
        web_content_link=_clean_text(str(file.get("webContentLink") or "")) or None,
        export_links=export_links,
        owners=owners,
    )


def _drive_query_literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _task_collection(tasklist: Mapping[str, Any]) -> GenericPanelCollection:
    return GenericPanelCollection(
        id=str(tasklist.get("id") or ""),
        label=_clean_text(str(tasklist.get("title") or "")) or "Untitled list",
    )


def _task_row(task: Mapping[str, Any], tasklist_id: str, tasklist_title: str) -> dict[str, Any]:
    return {
        "id": str(task.get("id") or ""),
        "title": _clean_text(str(task.get("title") or "")) or "(untitled task)",
        "due": _clean_text(str(task.get("due") or "")) or None,
        "status": _clean_text(str(task.get("status") or "")) or None,
        "updated": _clean_text(str(task.get("updated") or "")) or None,
        "notes": _clean_text(str(task.get("notes") or "")) or None,
        "tasklist_id": tasklist_id,
        "tasklist_title": tasklist_title,
        "completed": _clean_text(str(task.get("completed") or "")) or None,
        "web_view_link": _clean_text(str(task.get("webViewLink") or "")) or None,
        "deleted": bool(task.get("deleted")),
        "hidden": bool(task.get("hidden")),
    }


def _task_detail(task: Mapping[str, Any], tasklist_id: str, tasklist_title: str) -> dict[str, Any]:
    row = _task_row(task, tasklist_id, tasklist_title)
    assignment_info = task.get("assignmentInfo") or {}
    drive_resource_info = assignment_info.get("driveResourceInfo") if isinstance(assignment_info, Mapping) else {}
    space_info = assignment_info.get("spaceInfo") if isinstance(assignment_info, Mapping) else {}

    row.update(
        {
            "kind": _clean_text(str(task.get("kind") or "")) or None,
            "self_link": _clean_text(str(task.get("selfLink") or "")) or None,
            "parent": _clean_text(str(task.get("parent") or "")) or None,
            "position": _clean_text(str(task.get("position") or "")) or None,
            "assignment_surface": _clean_text(str(assignment_info.get("surfaceType") or "")) or None
            if isinstance(assignment_info, Mapping)
            else None,
            "assignment_link": _clean_text(str(assignment_info.get("linkToTask") or "")) or None
            if isinstance(assignment_info, Mapping)
            else None,
            "drive_file_id": _clean_text(str(drive_resource_info.get("driveFileId") or "")) or None
            if isinstance(drive_resource_info, Mapping)
            else None,
            "drive_resource_key": _clean_text(str(drive_resource_info.get("resourceKey") or "")) or None
            if isinstance(drive_resource_info, Mapping)
            else None,
            "space": _clean_text(str(space_info.get("space") or "")) or None
            if isinstance(space_info, Mapping)
            else None,
        }
    )
    return row


def _generic_drive_panel_config(service: str) -> GenericPanelConfigResponse:
    spec = GENERIC_DRIVE_PANEL_SPECS[service]
    return GenericPanelConfigResponse(
        service=service,
        list_endpoint=f"/panels/generic/{service}/list",
        columns=[
            GenericPanelColumn(key="title", label=spec["primary_label"], primary=True),
            GenericPanelColumn(key="modified", label="Modified", format="date"),
            GenericPanelColumn(key="owner", label="Owner"),
        ],
        detail_endpoint=f"/panels/generic/{service}/{{id}}",
        detail_renderer="file",
    )


def _generic_drive_row(file: Mapping[str, Any]) -> dict[str, Any]:
    summary = _drive_file_summary(file)
    return {
        "id": summary.id,
        "title": summary.name,
        "modified": summary.modified_time,
        "owner": summary.owner_name or summary.owner_email,
        "owner_name": summary.owner_name,
        "owner_email": summary.owner_email,
        "mime_type": summary.mime_type,
        "mime_label": _drive_mime_label(summary.mime_type),
        "thumbnail_link": summary.thumbnail_link,
        "web_view_link": summary.web_view_link,
        "preview_link": summary.preview_link,
        "size_bytes": summary.size_bytes,
        "shared": summary.shared,
        "starred": summary.starred,
        "trashed": summary.trashed,
    }


def _generic_drive_detail(file: Mapping[str, Any]) -> dict[str, Any]:
    detail = _drive_file_detail(file)
    owner_labels = [owner.display_name or owner.email for owner in detail.owners if owner.display_name or owner.email]
    return {
        **_generic_drive_row(file),
        "description": detail.description or None,
        "created": detail.created_time,
        "modified": detail.modified_time,
        "owner": detail.owner_name or detail.owner_email or ", ".join(owner_labels) or None,
        "owners": ", ".join(owner_labels) or None,
        "file_extension": detail.file_extension,
        "drive_id": detail.drive_id,
        "web_content_link": detail.web_content_link,
        "export_pdf_link": detail.export_links.get("application/pdf"),
    }


def _list_generic_drive_files(
    user_id: str,
    *,
    service: str,
    page_size: int,
    page_token: str | None,
    query: str | None,
    owner: str | None = None,
) -> GenericPanelListResponse:
    spec = GENERIC_DRIVE_PANEL_SPECS[service]
    query_parts = ["trashed = false", f"mimeType = '{spec['mime']}'"]
    if query:
        query_parts.append(f"name contains '{_drive_query_literal(query)}'")
    if owner == "me":
        query_parts.append("'me' in owners")
    elif owner == "others":
        query_parts.append("not 'me' in owners")

    params: dict[str, Any] = {
        "pageSize": page_size,
        "supportsAllDrives": True,
        "includeItemsFromAllDrives": True,
        "orderBy": "modifiedTime desc,name_natural",
        "q": " and ".join(query_parts),
    }
    if page_token:
        params["pageToken"] = page_token

    payload = _run_panel_gws(
        user_id,
        ["drive", "files", "list", "--params", json.dumps(params)],
    )
    rows = [
        _generic_drive_row(item)
        for item in payload.get("files", [])
        if isinstance(item, Mapping) and item.get("id")
    ]
    return GenericPanelListResponse(
        service=service,
        rows=rows,
        next_page_token=_clean_text(str(payload.get("nextPageToken") or "")) or None,
        collections=[],
    )


def _get_generic_drive_file(user_id: str, *, service: str, file_id: str) -> GenericPanelDetailResponse:
    expected_mime_type = GENERIC_DRIVE_PANEL_SPECS[service]["mime"]
    payload = _run_panel_gws(
        user_id,
        [
            "drive",
            "files",
            "get",
            "--params",
            json.dumps({"fileId": file_id, "supportsAllDrives": True}),
        ],
    )
    if _clean_text(str(payload.get("mimeType") or "")) != expected_mime_type:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found for this service.")

    return GenericPanelDetailResponse(service=service, item=_generic_drive_detail(payload))


def _people_value(person: Mapping[str, Any], field: str, key: str) -> str | None:
    payload = person.get(field) or []
    if not isinstance(payload, list):
        return None

    for item in payload:
        if not isinstance(item, Mapping):
            continue
        value = item.get(key)
        if value:
            cleaned = _clean_text(str(value))
            if cleaned:
                return cleaned
    return None


def _people_values(person: Mapping[str, Any], field: str, key: str) -> list[str]:
    payload = person.get(field) or []
    if not isinstance(payload, list):
        return []

    values: list[str] = []
    for item in payload:
        if not isinstance(item, Mapping):
            continue
        cleaned = _clean_text(str(item.get(key) or ""))
        if cleaned and cleaned not in values:
            values.append(cleaned)
    return values


def _person_row(person: Mapping[str, Any]) -> dict[str, Any]:
    resource_name = _clean_text(str(person.get("resourceName") or ""))
    person_id = resource_name.split("/")[-1] if resource_name else ""
    return {
        "id": person_id,
        "resource_name": resource_name or None,
        "name": _people_value(person, "names", "displayName") or "Unnamed contact",
        "email": _people_value(person, "emailAddresses", "value"),
        "organization": _people_value(person, "organizations", "name"),
        "job_title": _people_value(person, "organizations", "title"),
        "phone": _people_value(person, "phoneNumbers", "value"),
        "photo_url": _people_value(person, "photos", "url"),
    }


def _person_detail(person: Mapping[str, Any]) -> dict[str, Any]:
    row = _person_row(person)
    biographies = person.get("biographies") or []
    biography = None
    if isinstance(biographies, list):
        for entry in biographies:
            if not isinstance(entry, Mapping):
                continue
            biography = _clean_text(str(entry.get("value") or "")) or None
            if biography:
                break

    row.update(
        {
            "biography": biography,
            "emails": _people_values(person, "emailAddresses", "value"),
            "phones": _people_values(person, "phoneNumbers", "value"),
            "addresses": _people_values(person, "addresses", "formattedValue"),
            "urls": _people_values(person, "urls", "value"),
            "etag": _clean_text(str(person.get("etag") or "")) or None,
        }
    )
    return row


def _people_panel_config() -> GenericPanelConfigResponse:
    return GenericPanelConfigResponse(
        service="people",
        list_endpoint="/panels/generic/people/list",
        columns=[
            GenericPanelColumn(key="name", label="Name", primary=True),
            GenericPanelColumn(key="email", label="Email"),
            GenericPanelColumn(key="organization", label="Organization"),
        ],
        detail_endpoint="/panels/generic/people/{id}",
        detail_renderer="person",
    )


def _classroom_course_row(course: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": _clean_text(str(course.get("id") or "")),
        "name": _clean_text(str(course.get("name") or "")) or "Untitled course",
        "section": _clean_text(str(course.get("section") or "")) or None,
        "state": _clean_text(str(course.get("courseState") or "")) or None,
        "owner_id": _clean_text(str(course.get("ownerId") or "")) or None,
        "room": _clean_text(str(course.get("room") or "")) or None,
        "alternate_link": _clean_text(str(course.get("alternateLink") or "")) or None,
        "enrollment_code": _clean_text(str(course.get("enrollmentCode") or "")) or None,
    }


def _classroom_course_detail(course: Mapping[str, Any]) -> dict[str, Any]:
    row = _classroom_course_row(course)
    row.update(
        {
            "description": _clean_text(str(course.get("description") or "")) or None,
            "heading": _clean_text(str(course.get("descriptionHeading") or "")) or None,
            "creation_time": _clean_text(str(course.get("creationTime") or "")) or None,
            "update_time": _clean_text(str(course.get("updateTime") or "")) or None,
            "calendar_id": _clean_text(str(course.get("calendarId") or "")) or None,
            "teacher_folder_id": _clean_text(str((course.get("teacherFolder") or {}).get("id") or "")) or None
            if isinstance(course.get("teacherFolder"), Mapping)
            else None,
        }
    )
    return row


def _classroom_panel_config() -> GenericPanelConfigResponse:
    return GenericPanelConfigResponse(
        service="classroom",
        list_endpoint="/panels/generic/classroom/list",
        columns=[
            GenericPanelColumn(key="name", label="Course", primary=True),
            GenericPanelColumn(key="section", label="Section"),
            GenericPanelColumn(key="state", label="State"),
        ],
        detail_endpoint="/panels/generic/classroom/{id}",
        detail_renderer="course",
    )


def _safe_run_panel_gws(user_id: str, argv: list[str]) -> dict[str, Any]:
    try:
        return _run_panel_gws(user_id, argv)
    except HTTPException:
        return {}


def _classroom_user_profile(user_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Shape a userProfiles.get response into {user_id, name, photo_url}."""
    name = payload.get("name") if isinstance(payload.get("name"), Mapping) else {}
    photo = _clean_text(str(payload.get("photoUrl") or ""))
    if photo.startswith("//"):
        photo = f"https:{photo}"
    return {
        "user_id": user_id,
        "name": _clean_text(str(name.get("fullName") or "")) or None,
        "photo_url": photo or None,
    }


def _enrich_courses_with_owner(user_id: str, rows: list[dict[str, Any]]) -> None:
    """Resolve each course's ownerId to a teacher name + photo, in place.

    Classroom's courses.list returns only ownerId; the real home cards show
    the teacher's name and avatar on the banner. We resolve the unique owner
    ids via userProfiles.get (1-2 calls at this scale) and tolerate failures
    so a profile we can't read just leaves the card without a teacher line.
    """
    owner_ids = {str(row.get("owner_id")) for row in rows if row.get("owner_id")}
    profiles: dict[str, dict[str, Any]] = {}
    for owner_id in owner_ids:
        profile_payload = _safe_run_panel_gws(
            user_id,
            ["classroom", "userProfiles", "get", "--params", json.dumps({"userId": owner_id})],
        )
        if profile_payload:
            profiles[owner_id] = _classroom_user_profile(owner_id, profile_payload)
    for row in rows:
        profile = profiles.get(str(row.get("owner_id")))
        if profile:
            row["owner_name"] = profile["name"]
            row["owner_photo_url"] = profile["photo_url"]


def _classroom_person_row(person: Mapping[str, Any]) -> dict[str, Any]:
    profile = person.get("profile") if isinstance(person.get("profile"), Mapping) else {}
    name = profile.get("name") if isinstance(profile.get("name"), Mapping) else {}
    photo = _clean_text(str(profile.get("photoUrl") or ""))
    if photo.startswith("//"):
        photo = f"https:{photo}"
    return {
        "user_id": _clean_text(str(person.get("userId") or profile.get("id") or "")) or None,
        "name": _clean_text(str(name.get("fullName") or "")) or "Unknown",
        "email": _clean_text(str(profile.get("emailAddress") or "")) or None,
        "photo_url": photo or None,
    }


def _classroom_attachment(material: Mapping[str, Any]) -> dict[str, Any] | None:
    """Normalize one Classroom material into {kind, title, link, thumbnail}.

    Classroom posts/coursework attach materials in four shapes (driveFile,
    form, youtubeVideo, link); the web UI renders each as a card. We flatten
    them to a single shape so the panel can render attachment chips.
    """
    if not isinstance(material, Mapping):
        return None
    if isinstance(material.get("driveFile"), Mapping):
        drive = material["driveFile"].get("driveFile") if isinstance(material["driveFile"].get("driveFile"), Mapping) else material["driveFile"]
        drive = drive if isinstance(drive, Mapping) else {}
        return {
            "kind": "drive",
            "title": _clean_text(str(drive.get("title") or "")) or "Drive file",
            "link": _clean_text(str(drive.get("alternateLink") or "")) or None,
            "thumbnail": _clean_text(str(drive.get("thumbnailUrl") or "")) or None,
        }
    if isinstance(material.get("form"), Mapping):
        form = material["form"]
        return {
            "kind": "form",
            "title": _clean_text(str(form.get("title") or "")) or "Google Form",
            "link": _clean_text(str(form.get("formUrl") or "")) or None,
            "thumbnail": _clean_text(str(form.get("thumbnailUrl") or "")) or None,
        }
    if isinstance(material.get("youtubeVideo"), Mapping):
        video = material["youtubeVideo"]
        return {
            "kind": "youtube",
            "title": _clean_text(str(video.get("title") or "")) or "YouTube video",
            "link": _clean_text(str(video.get("alternateLink") or "")) or None,
            "thumbnail": _clean_text(str(video.get("thumbnailUrl") or "")) or None,
        }
    if isinstance(material.get("link"), Mapping):
        link = material["link"]
        return {
            "kind": "link",
            "title": _clean_text(str(link.get("title") or "")) or _clean_text(str(link.get("url") or "")) or "Link",
            "link": _clean_text(str(link.get("url") or "")) or None,
            "thumbnail": _clean_text(str(link.get("thumbnailUrl") or "")) or None,
        }
    return None


def _classroom_attachments(materials: Any) -> list[dict[str, Any]]:
    if not isinstance(materials, list):
        return []
    out: list[dict[str, Any]] = []
    for material in materials:
        attachment = _classroom_attachment(material)
        if attachment:
            out.append(attachment)
    return out


def _classroom_announcement_row(item: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": _clean_text(str(item.get("id") or "")),
        "text": _clean_multiline(str(item.get("text") or "")) or None,
        "state": _clean_text(str(item.get("state") or "")) or None,
        "creation_time": _clean_text(str(item.get("creationTime") or "")) or None,
        "update_time": _clean_text(str(item.get("updateTime") or "")) or None,
        "alternate_link": _clean_text(str(item.get("alternateLink") or "")) or None,
        "creator_user_id": _clean_text(str(item.get("creatorUserId") or "")) or None,
        "attachments": _classroom_attachments(item.get("materials")),
    }


def _classroom_material_row(item: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": _clean_text(str(item.get("id") or "")),
        "title": _clean_text(str(item.get("title") or "")) or "Untitled material",
        "description": _clean_multiline(str(item.get("description") or "")) or None,
        "state": _clean_text(str(item.get("state") or "")) or None,
        "creation_time": _clean_text(str(item.get("creationTime") or "")) or None,
        "update_time": _clean_text(str(item.get("updateTime") or "")) or None,
        "alternate_link": _clean_text(str(item.get("alternateLink") or "")) or None,
        "attachments": _classroom_attachments(item.get("materials")),
    }


def _classroom_submission_summary(submission: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": _clean_text(str(submission.get("id") or "")),
        "state": _clean_text(str(submission.get("state") or "")) or None,
        "late": bool(submission.get("late")),
        "assigned_grade": submission.get("assignedGrade"),
        "draft_grade": submission.get("draftGrade"),
        "alternate_link": _clean_text(str(submission.get("alternateLink") or "")) or None,
        "update_time": _clean_text(str(submission.get("updateTime") or "")) or None,
    }


def _classroom_coursework_row(item: Mapping[str, Any], submission: Mapping[str, Any] | None) -> dict[str, Any]:
    due_date = item.get("dueDate") if isinstance(item.get("dueDate"), Mapping) else None
    due_time = item.get("dueTime") if isinstance(item.get("dueTime"), Mapping) else None
    due_iso: str | None = None
    if isinstance(due_date, Mapping):
        year = due_date.get("year")
        month = due_date.get("month")
        day = due_date.get("day")
        if year and month and day:
            hour = int(due_time.get("hours") or 0) if isinstance(due_time, Mapping) else 0
            minute = int(due_time.get("minutes") or 0) if isinstance(due_time, Mapping) else 0
            try:
                due_iso = datetime(int(year), int(month), int(day), hour, minute, tzinfo=UTC).isoformat()
            except (TypeError, ValueError):
                due_iso = None

    return {
        "id": _clean_text(str(item.get("id") or "")),
        "title": _clean_text(str(item.get("title") or "")) or "Untitled assignment",
        "description": _clean_multiline(str(item.get("description") or "")) or None,
        "work_type": _clean_text(str(item.get("workType") or "")) or None,
        "state": _clean_text(str(item.get("state") or "")) or None,
        "max_points": item.get("maxPoints"),
        "due": due_iso,
        "alternate_link": _clean_text(str(item.get("alternateLink") or "")) or None,
        "creation_time": _clean_text(str(item.get("creationTime") or "")) or None,
        "update_time": _clean_text(str(item.get("updateTime") or "")) or None,
        "submission": _classroom_submission_summary(submission) if submission else None,
        "attachments": _classroom_attachments(item.get("materials")),
    }


_CHAT_API_BASE = "https://chat.googleapis.com/v1"


def _chat_self_person_id(user_id: str) -> str:
    """Chat user ids ("users/{id}") reuse the People person id, so people/me
    tells us which space member / message sender is the signed-in user."""
    payload = _google_rest(
        user_id,
        "GET",
        f"{_PEOPLE_API_BASE}/people/me",
        params={"personFields": "names"},
    )
    resource_name = _clean_text(str(payload.get("resourceName") or ""))
    return resource_name.split("/")[-1] if resource_name else ""


def _people_names_by_id(
    user_id: str, person_ids: list[str], access_token: str | None = None
) -> dict[str, str]:
    """User-auth Chat memberships and senders come back as bare users/{id}
    with no displayName, so resolve them through People (chat user ids are
    People person ids). Best-effort: unresolvable people stay unnamed."""
    ids = [pid for pid in dict.fromkeys(person_ids) if pid]
    names: dict[str, str] = {}
    for start in range(0, len(ids), 50):
        chunk = ids[start : start + 50]
        try:
            payload = _google_rest(
                user_id,
                "GET",
                f"{_PEOPLE_API_BASE}/people:batchGet",
                params={
                    "resourceNames": [f"people/{pid}" for pid in chunk],
                    "personFields": "names",
                },
                access_token=access_token,
            )
        except HTTPException:
            continue
        for response in payload.get("responses", []):
            if not isinstance(response, Mapping):
                continue
            person = response.get("person")
            if not isinstance(person, Mapping):
                continue
            resource = _clean_text(str(person.get("resourceName") or ""))
            person_id = resource.split("/")[-1] if resource else ""
            display = next(
                (
                    _clean_text(str(name.get("displayName") or ""))
                    for name in person.get("names") or []
                    if isinstance(name, Mapping) and _clean_text(str(name.get("displayName") or ""))
                ),
                "",
            )
            if person_id and display:
                names[person_id] = display
    return names


def _chat_member_rows(
    user_id: str,
    space_id: str,
    self_person_id: str,
    resolve_names: bool = True,
    access_token: str | None = None,
) -> list[ChatSpaceMember]:
    payload = _google_rest(
        user_id,
        "GET",
        f"{_CHAT_API_BASE}/spaces/{quote(space_id, safe='')}/members",
        params={"pageSize": 100},
        access_token=access_token,
    )
    members: list[ChatSpaceMember] = []
    for item in payload.get("memberships", []):
        if not isinstance(item, Mapping):
            continue
        member = item.get("member")
        if not isinstance(member, Mapping):
            continue
        member_resource = _clean_text(str(member.get("name") or ""))
        member_id = member_resource.split("/")[-1] if member_resource else ""
        members.append(
            ChatSpaceMember(
                user_id=member_id,
                display_name=_clean_text(str(member.get("displayName") or "")) or None,
                role=_clean_text(str(item.get("role") or "")) or None,
                member_type=_clean_text(str(member.get("type") or "")) or None,
                is_self=bool(member_id) and member_id == self_person_id,
            )
        )
    if resolve_names:
        unnamed = [member.user_id for member in members if member.user_id and not member.display_name]
        if unnamed:
            resolved = _people_names_by_id(user_id, unnamed, access_token=access_token)
            for member in members:
                if not member.display_name:
                    member.display_name = resolved.get(member.user_id) or None
    return members


def _chat_other_member(members: list[ChatSpaceMember]) -> ChatSpaceMember | None:
    return next(
        (member for member in members if not member.is_self and (member.member_type or "").upper() == "HUMAN"),
        None,
    ) or next((member for member in members if not member.is_self), None)


def _chat_attachment_names(attachments: Any) -> list[str]:
    """Attachment labels, preferring contentName but never dropping a file that
    lacks one (snapshot attachments sometimes omit it) — fall back to the type
    or a generic label so the message still shows it has an attachment."""
    names: list[str] = []
    for attachment in attachments or []:
        if not isinstance(attachment, Mapping):
            continue
        label = (
            _clean_text(str(attachment.get("contentName") or ""))
            or _clean_text(str(attachment.get("contentType") or ""))
            or "Attachment"
        )
        names.append(label)
    return names


def _chat_link_labels(annotations: Any) -> list[str]:
    """Surface RICH_LINK annotations (a shared link or a Meet huddle) so
    annotation-only messages aren't rendered blank. USER_MENTION / SLASH_COMMAND
    annotations carry no standalone content, so they're ignored here."""
    labels: list[str] = []
    for annotation in annotations or []:
        if not isinstance(annotation, Mapping):
            continue
        if _clean_text(str(annotation.get("type") or "")).upper() != "RICH_LINK":
            continue
        metadata = annotation.get("richLinkMetadata")
        if not isinstance(metadata, Mapping):
            continue
        if _clean_text(str(metadata.get("richLinkType") or "")).upper() == "MEET_SPACE":
            label = "Video call"
        else:
            label = _clean_text(str(metadata.get("uri") or ""))
        if label and label not in labels:
            labels.append(label)
    return labels


def _chat_message_row(
    message: Mapping[str, Any],
    name_by_user: Mapping[str, str],
    self_person_id: str,
) -> ChatMessageItem:
    resource = _clean_text(str(message.get("name") or ""))
    sender = message.get("sender") if isinstance(message.get("sender"), Mapping) else {}
    sender_resource = _clean_text(str(sender.get("name") or ""))
    sender_id = sender_resource.split("/")[-1] if sender_resource else ""

    attachment_names = _chat_attachment_names(message.get("attachment"))
    link_labels = _chat_link_labels(message.get("annotations"))

    # A forwarded file/message carries its body inside quotedMessageSnapshot,
    # not the top-level text, so pull text, attachments and links from there.
    # Only quoteType FORWARD is treated as a forward; a bare quote is a REPLY.
    quoted_text: str | None = None
    is_forwarded = False
    quoted = message.get("quotedMessageMetadata")
    if isinstance(quoted, Mapping):
        is_forwarded = _clean_text(str(quoted.get("quoteType") or "")).upper() == "FORWARD"
        snapshot = quoted.get("quotedMessageSnapshot")
        if isinstance(snapshot, Mapping):
            quoted_text = _clean_multiline(str(snapshot.get("text") or "")) or None
            attachment_names.extend(_chat_attachment_names(snapshot.get("attachments")))
            for label in _chat_link_labels(snapshot.get("annotations")):
                if label not in link_labels:
                    link_labels.append(label)

    return ChatMessageItem(
        id=resource.split("/")[-1] if resource else "",
        text=_clean_multiline(str(message.get("text") or "")) or None,
        sender_id=sender_id or None,
        # Message senders carry no displayName; resolve via the member roster.
        sender_name=name_by_user.get(sender_id),
        sender_type=_clean_text(str(sender.get("type") or "")) or None,
        is_self=bool(sender_id) and sender_id == self_person_id,
        create_time=_clean_text(str(message.get("createTime") or "")) or None,
        attachment_names=attachment_names,
        quoted_text=quoted_text,
        is_forwarded=is_forwarded,
        link_labels=link_labels,
    )


def _chat_space_row(space: Mapping[str, Any]) -> dict[str, Any]:
    resource_name = _clean_text(str(space.get("name") or ""))
    space_id = resource_name.split("/")[-1] if resource_name else ""
    return {
        "id": space_id,
        "resource_name": resource_name or None,
        "display_name": _clean_text(str(space.get("displayName") or "")) or "Unnamed space",
        "space_type": _clean_text(str(space.get("spaceType") or "")) or None,
        "history_state": _clean_text(str(space.get("historyState") or "")) or None,
        "space_threading_state": _clean_text(str(space.get("spaceThreadingState") or "")) or None,
        "space_uri": _clean_text(str(space.get("spaceUri") or "")) or None,
        "import_mode": bool(space.get("importMode")),
        "admin_installed": bool(space.get("adminInstalled")),
    }


def _chat_space_detail(space: Mapping[str, Any]) -> dict[str, Any]:
    row = _chat_space_row(space)
    row.update(
        {
            "external_user_allowed": bool(space.get("externalUserAllowed")),
            "customer": _clean_text(str(space.get("customer") or "")) or None,
        }
    )
    return row


def _chat_panel_config() -> GenericPanelConfigResponse:
    return GenericPanelConfigResponse(
        service="chat",
        list_endpoint="/panels/generic/chat/list",
        columns=[
            GenericPanelColumn(key="display_name", label="Space", primary=True),
            GenericPanelColumn(key="space_type", label="Type"),
            GenericPanelColumn(key="history_state", label="History"),
        ],
        detail_endpoint="/panels/generic/chat/{id}",
        detail_renderer="space",
    )


@router.get("/gmail/threads", response_model=GmailThreadListResponse)
def list_gmail_threads(
    label_id: str | None = Query(default="INBOX"),
    page_size: int = Query(default=50, ge=1, le=50),
    page_token: str | None = Query(default=None),
    query: str | None = Query(default=None),
    refresh: bool = Query(default=False),
    current_user: CurrentUser = Depends(get_current_user),
) -> GmailThreadListResponse:
    cache_key = ("gmail_list", current_user.id, label_id or "", page_token or "", query or "", page_size)
    if not refresh:
        cached = _panel_cache_get(cache_key)
        if cached is not None:
            return cached

    params: dict[str, Any] = {
        "userId": "me",
        "maxResults": page_size,
    }
    if label_id:
        params["labelIds"] = [label_id]
    if page_token:
        params["pageToken"] = page_token
    if query:
        params["q"] = query

    listing = _run_panel_gws(
        current_user.id,
        ["gmail", "users", "threads", "list", "--params", json.dumps(params)],
    )

    items = [item for item in listing.get("threads", []) if isinstance(item, Mapping) and item.get("id")]

    summaries: list[GmailThreadSummary] = []
    if items:
        # One token read for the whole page: the threads.list call above went
        # through gws_exec, which already refreshed the token if it was
        # stale, so the fan-out below can share it instead of re-reading
        # (and potentially race-refreshing) it once per thread.
        access_token = _current_access_token(current_user.id)

        def fetch_summary(item: Mapping[str, Any]) -> GmailThreadSummary | None:
            try:
                detail = _run_panel_gws_with_token(
                    [
                        "gmail",
                        "users",
                        "threads",
                        "get",
                        "--params",
                        json.dumps(
                            {
                                "userId": "me",
                                "id": str(item["id"]),
                                "format": "metadata",
                                "metadataHeaders": ["Subject", "From", "To", "Date"],
                            }
                        ),
                    ],
                    access_token,
                )
            except HTTPException:
                # One unreadable thread shouldn't blank the whole page.
                return None
            return _thread_summary(detail, fallback_snippet=str(item.get("snippet") or ""))

        # The per-thread metadata reads are independent Google API calls;
        # running them sequentially made a 50-thread page take dozens of
        # round trips back to back.
        with ThreadPoolExecutor(max_workers=min(10, len(items))) as pool:
            summaries = [summary for summary in pool.map(fetch_summary, items) if summary is not None]

    response = GmailThreadListResponse(
        threads=summaries,
        next_page_token=str(listing.get("nextPageToken")) if listing.get("nextPageToken") else None,
    )
    _panel_cache_put(cache_key, response)
    return response


@router.get("/gmail/threads/{thread_id}", response_model=GmailThreadDetail)
def get_gmail_thread(
    thread_id: str,
    refresh: bool = Query(default=False),
    current_user: CurrentUser = Depends(get_current_user),
) -> GmailThreadDetail:
    cache_key = ("gmail_thread", current_user.id, thread_id)
    if not refresh:
        cached = _panel_cache_get(cache_key)
        if cached is not None:
            return cached

    detail = _run_panel_gws(
        current_user.id,
        [
            "gmail",
            "users",
            "threads",
            "get",
            "--params",
            json.dumps({"userId": "me", "id": thread_id, "format": "full"}),
        ],
    )
    response = _thread_detail(current_user.id, detail)
    _panel_cache_put(cache_key, response)
    return response


# Attachment bytes never change for a given message, so cache them longer
# and let the browser cache them too (inline images hit this endpoint).
_ATTACHMENT_CACHE_TTL_SECONDS = 3600.0
_ATTACHMENT_CACHE_MAX_BYTES = 512_000
_ATTACHMENT_MIME_RE = re.compile(r"^[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+$")
_ATTACHMENT_INLINE_MIMES = {"application/pdf"}


def _decode_base64url_bytes(data: str) -> bytes | None:
    padded = data + "=" * (-len(data) % 4)
    try:
        return base64.urlsafe_b64decode(padded)
    except Exception:
        return None


@router.get("/gmail/messages/{message_id}/attachments/{attachment_id}")
def get_gmail_attachment(
    message_id: str,
    attachment_id: str,
    mime: str = Query(default="application/octet-stream"),
    filename: str = Query(default=""),
    current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    cache_key = ("gmail_attachment", current_user.id, message_id, attachment_id)
    raw = _panel_cache_get(cache_key)
    if raw is None:
        data = _fetch_attachment_data(current_user.id, message_id, attachment_id)
        raw = _decode_base64url_bytes(data) if data else None
        if raw is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment could not be loaded.")
        if len(raw) <= _ATTACHMENT_CACHE_MAX_BYTES:
            _panel_cache_put(cache_key, raw, ttl=_ATTACHMENT_CACHE_TTL_SECONDS)

    media_type = mime.lower() if _ATTACHMENT_MIME_RE.match(mime) else "application/octet-stream"
    safe_name = re.sub(r"[^\w. ()+-]", "_", filename).strip()[:120] or "attachment"
    # Only render trusted-to-be-passive types inline. SVG is excluded — as a
    # navigated document it can run scripts on our origin (it still renders
    # fine inside <img> tags, where scripts never execute). Anything else
    # (e.g. text/html riding in an email) downloads instead.
    inline = (
        media_type.startswith("image/") and media_type != "image/svg+xml"
    ) or media_type in _ATTACHMENT_INLINE_MIMES
    disposition = "inline" if inline else "attachment"
    headers = {
        "Content-Disposition": f'{disposition}; filename="{safe_name}"',
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    }
    # Belt-and-braces for email-sourced bytes: no scripts/plugins even if a
    # browser navigates straight to the URL. PDFs are exempt because the
    # sandbox directive breaks some built-in PDF viewers.
    if media_type != "application/pdf":
        headers["Content-Security-Policy"] = "sandbox"
    return Response(content=raw, media_type=media_type, headers=headers)


_EMAIL_ADDRESS_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")

# Labels the panel may flip directly. TRASH deliberately excluded — the API
# requires the dedicated trash method for that.
_PANEL_MODIFIABLE_LABELS = {"STARRED", "UNREAD", "INBOX", "IMPORTANT", "SPAM"}


def _clean_recipients(values: list[str], field: str) -> list[str]:
    recipients: list[str] = []
    for value in values:
        recipient = _clean_text(value)
        if not recipient:
            continue
        if not _EMAIL_ADDRESS_RE.match(recipient):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f'"{recipient}" in {field} is not a valid email address.',
            )
        if recipient not in recipients:
            recipients.append(recipient)
    return recipients


_GMAIL_ATTACHMENTS_MAX_TOTAL_BYTES = 15 * 1024 * 1024


def _send_gmail_email(
    user_id: str,
    request: GmailSendRequest,
    attachments: list[tuple[str, str, bytes]],
    message_id: str | None = None,
) -> GmailSendResponse:
    """Build the MIME message and send it as the user.

    ``attachments`` is a list of (filename, mime_type, data) tuples. Direct
    panel sends pass the browser's bytes straight through — nothing is
    persisted server-side.
    """
    to = _clean_recipients(request.to, "To")
    cc = _clean_recipients(request.cc, "Cc")
    bcc = _clean_recipients(request.bcc, "Bcc")
    if not to and not cc and not bcc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Add at least one recipient.",
        )

    subject = _clean_text(request.subject)
    body_text = request.body_text.strip()
    if not subject and not body_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Add a subject or a message body before sending.",
        )

    message = EmailMessage()
    if to:
        message["To"] = ", ".join(to)
    if cc:
        message["Cc"] = ", ".join(cc)
    if bcc:
        message["Bcc"] = ", ".join(bcc)
    if subject:
        message["Subject"] = subject
    in_reply_to = _clean_text(request.in_reply_to or "")
    if in_reply_to:
        message["In-Reply-To"] = in_reply_to
        message["References"] = _clean_text(request.references or "") or in_reply_to
    # A caller-supplied, deterministic Message-ID lets the Actions execute path
    # reconcile an ambiguous send (crash after Gmail accepted) by searching SENT
    # for rfc822msgid:<id>, so a reply is sent at most once.
    if message_id:
        message["Message-ID"] = message_id
    message.set_content(body_text)

    for filename, mime_type, data in attachments:
        maintype, _, subtype = (mime_type or "application/octet-stream").partition("/")
        message.add_attachment(
            data,
            maintype=maintype or "application",
            subtype=subtype or "octet-stream",
            filename=filename or "attachment",
        )

    body: dict[str, Any] = {
        "raw": base64.urlsafe_b64encode(message.as_bytes()).decode("ascii").rstrip("="),
    }
    if request.thread_id:
        body["threadId"] = request.thread_id

    # REST, not the gws CLI: `raw` must travel in the request body and the
    # CLI's --params mapping cannot express that (it never could — plain
    # panel sends were failing the same way).
    payload = _google_rest(
        user_id,
        "POST",
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
        json_body=body,
    )
    invalidate_gmail_cache(user_id)

    label_ids = payload.get("labelIds")
    return GmailSendResponse(
        id=str(payload.get("id") or ""),
        thread_id=str(payload.get("threadId")) if payload.get("threadId") else None,
        label_ids=[str(label_id) for label_id in label_ids] if isinstance(label_ids, list) else [],
    )


@router.post("/gmail/send", response_model=GmailSendResponse)
def send_gmail_message(
    request: GmailSendRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> GmailSendResponse:
    return _send_gmail_email(current_user.id, request, [])


@router.post("/gmail/send-with-attachments", response_model=GmailSendResponse)
async def send_gmail_message_with_attachments(
    payload: str = Form(...),
    files: list[UploadFile] = File(default=[]),
    current_user: CurrentUser = Depends(get_current_user),
) -> GmailSendResponse:
    """Direct compose send with attachments: multipart in, bytes forwarded
    into the MIME message in this same request, never stored server-side.
    """
    try:
        request = GmailSendRequest.model_validate_json(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid send payload.",
        ) from exc

    attachments: list[tuple[str, str, bytes]] = []
    total = 0
    for upload in files:
        data = await upload.read()
        total += len(data)
        if total > _GMAIL_ATTACHMENTS_MAX_TOTAL_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Attachments exceed the 15 MB total limit.",
            )
        if data:
            attachments.append(
                (upload.filename or "attachment", upload.content_type or "application/octet-stream", data)
            )

    return _send_gmail_email(current_user.id, request, attachments)


@router.post("/gmail/threads/{thread_id}/modify", response_model=None)
def modify_gmail_thread(
    thread_id: str,
    request: GmailThreadModifyRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    add_labels = [label for label in request.add_label_ids if label in _PANEL_MODIFIABLE_LABELS]
    remove_labels = [label for label in request.remove_label_ids if label in _PANEL_MODIFIABLE_LABELS]
    if not add_labels and not remove_labels:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No supported label changes requested.",
        )

    # REST, not the gws CLI: the CLI does not mark addLabelIds/removeLabelIds
    # as repeated, so it stringifies the array (["UNREAD"]) into a single
    # bogus label id and Gmail rejects it with `Invalid label: ["UNREAD"]`.
    # The REST modify endpoint takes the JSON arrays directly.
    body: dict[str, Any] = {}
    if add_labels:
        body["addLabelIds"] = add_labels
    if remove_labels:
        body["removeLabelIds"] = remove_labels

    payload = _google_rest(
        current_user.id,
        "POST",
        f"https://gmail.googleapis.com/gmail/v1/users/me/threads/{thread_id}/modify",
        json_body=body,
    )
    invalidate_gmail_cache(current_user.id)
    return {"id": str(payload.get("id") or thread_id)}


@router.post("/gmail/threads/{thread_id}/trash", response_model=None)
def trash_gmail_thread(
    thread_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    payload = _run_panel_gws_mutation(
        current_user.id,
        ["gmail", "users", "threads", "trash", "--params", json.dumps({"userId": "me", "id": thread_id})],
    )
    invalidate_gmail_cache(current_user.id)
    return {"id": str(payload.get("id") or thread_id)}


@router.get("/calendar/events", response_model=CalendarEventListResponse)
def list_calendar_events(
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
    calendar_id: str = Query(default="primary"),
    page_size: int = Query(default=60, ge=1, le=250),
    page_token: str | None = Query(default=None),
    query: str | None = Query(default=None),
    single_events: bool = Query(default=True),
    order_by: str = Query(default="startTime", pattern="^(startTime|updated)$"),
    current_user: CurrentUser = Depends(get_current_user),
) -> CalendarEventListResponse:
    default_start, default_end = _default_calendar_range()
    range_start = _normalize_calendar_range(start, default_start)
    range_end = _normalize_calendar_range(end, default_end)

    params: dict[str, Any] = {
        "calendarId": calendar_id,
        "timeMin": range_start,
        "timeMax": range_end,
        "maxResults": page_size,
        "singleEvents": single_events,
        "orderBy": order_by,
    }
    if page_token:
        params["pageToken"] = page_token
    if query:
        params["q"] = query

    payload = _run_panel_gws(
        current_user.id,
        ["calendar", "events", "list", "--params", json.dumps(params)],
    )
    events = [
        _calendar_event_summary(calendar_id, item)
        for item in payload.get("items", [])
        if isinstance(item, Mapping) and item.get("id")
    ]

    return CalendarEventListResponse(
        calendar_id=calendar_id,
        range_start=range_start,
        range_end=range_end,
        events=events,
        next_page_token=_clean_text(str(payload.get("nextPageToken") or "")) or None,
    )


@router.get("/calendar/events/{event_id}", response_model=CalendarEventDetail)
def get_calendar_event(
    event_id: str,
    calendar_id: str = Query(default="primary"),
    current_user: CurrentUser = Depends(get_current_user),
) -> CalendarEventDetail:
    payload = _run_panel_gws(
        current_user.id,
        [
            "calendar",
            "events",
            "get",
            "--params",
            json.dumps({"calendarId": calendar_id, "eventId": event_id, "maxAttendees": 50}),
        ],
    )
    return _calendar_event_detail(calendar_id, payload)


_CALENDAR_API_BASE = "https://www.googleapis.com/calendar/v3"
_CALENDAR_RSVP_RESPONSES = {"accepted", "tentative", "declined"}


@router.get("/calendar/calendars", response_model=CalendarListResponse)
def list_calendars(current_user: CurrentUser = Depends(get_current_user)) -> CalendarListResponse:
    payload = _google_rest(
        current_user.id,
        "GET",
        f"{_CALENDAR_API_BASE}/users/me/calendarList",
        params={"maxResults": 50, "minAccessRole": "reader"},
    )
    entries: list[CalendarListEntry] = []
    for item in payload.get("items", []):
        if not isinstance(item, Mapping) or not item.get("id") or item.get("hidden"):
            continue
        entries.append(
            CalendarListEntry(
                id=str(item["id"]),
                summary=_clean_text(str(item.get("summaryOverride") or item.get("summary") or item["id"])),
                primary=bool(item.get("primary")),
                access_role=_clean_text(str(item.get("accessRole") or "")) or None,
                selected=bool(item.get("selected")) or bool(item.get("primary")),
                background_color=_clean_text(str(item.get("backgroundColor") or "")) or None,
            )
        )
    entries.sort(key=lambda entry: (not entry.primary, entry.summary.lower()))
    return CalendarListResponse(calendars=entries)


def _calendar_boundary_payload(value: str, is_all_day: bool, time_zone: str | None) -> dict[str, Any]:
    raw = _clean_text(value)
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Event start and end are required.",
        )
    if is_all_day:
        return {"date": raw[:10]}
    body: dict[str, Any] = {"dateTime": raw}
    if time_zone:
        body["timeZone"] = time_zone
    return body


@router.post("/calendar/events", response_model=CalendarEventDetail)
def create_calendar_event(
    request: CalendarEventCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> CalendarEventDetail:
    attendees: list[str] = []
    for email in request.attendees:
        cleaned = _clean_text(email)
        if not cleaned:
            continue
        if not _EMAIL_ADDRESS_RE.match(cleaned):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid guest email: {cleaned}",
            )
        if cleaned not in attendees:
            attendees.append(cleaned)

    body: dict[str, Any] = {
        "summary": _clean_text(request.title) or "(No title)",
        "start": _calendar_boundary_payload(request.start, request.is_all_day, request.time_zone),
        "end": _calendar_boundary_payload(request.end, request.is_all_day, request.time_zone),
    }
    description = _clean_multiline(request.description)
    if description:
        body["description"] = description
    location = _clean_text(request.location)
    if location:
        body["location"] = location
    if attendees:
        body["attendees"] = [{"email": email} for email in attendees]

    params: dict[str, Any] = {
        "sendUpdates": "all" if (attendees and request.notify_guests) else "none",
    }
    if request.add_meet:
        params["conferenceDataVersion"] = 1
        body["conferenceData"] = {
            "createRequest": {
                "requestId": uuid4().hex,
                "conferenceSolutionKey": {"type": "hangoutsMeet"},
            }
        }

    payload = _google_rest(
        current_user.id,
        "POST",
        f"{_CALENDAR_API_BASE}/calendars/{quote(request.calendar_id)}/events",
        params=params,
        json_body=body,
    )
    return _calendar_event_detail(request.calendar_id, payload)


@router.delete("/calendar/events/{event_id}", response_model=None)
def delete_calendar_event(
    event_id: str,
    calendar_id: str = Query(default="primary"),
    notify_guests: bool = Query(default=False),
    current_user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    _google_rest(
        current_user.id,
        "DELETE",
        f"{_CALENDAR_API_BASE}/calendars/{quote(calendar_id)}/events/{quote(event_id)}",
        params={"sendUpdates": "all" if notify_guests else "none"},
    )
    return {"id": event_id}


@router.post("/calendar/events/{event_id}/respond", response_model=CalendarEventDetail)
def respond_calendar_event(
    event_id: str,
    request: CalendarEventRespondRequest,
    calendar_id: str = Query(default="primary"),
    current_user: CurrentUser = Depends(get_current_user),
) -> CalendarEventDetail:
    response_value = request.response.strip().lower()
    if response_value not in _CALENDAR_RSVP_RESPONSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="RSVP must be accepted, tentative, or declined.",
        )

    event_url = f"{_CALENDAR_API_BASE}/calendars/{quote(calendar_id)}/events/{quote(event_id)}"
    event = _google_rest(current_user.id, "GET", event_url, params={"maxAttendees": 50})
    updated_attendees: list[dict[str, Any]] = []
    found_self = False
    for attendee in event.get("attendees", []):
        if not isinstance(attendee, Mapping):
            continue
        entry = dict(attendee)
        if entry.get("self"):
            entry["responseStatus"] = response_value
            found_self = True
        updated_attendees.append(entry)
    if not found_self:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You are not an attendee on this event.",
        )

    payload = _google_rest(
        current_user.id,
        "PATCH",
        event_url,
        params={"sendUpdates": "none"},
        json_body={"attendees": updated_attendees},
    )
    return _calendar_event_detail(calendar_id, payload)


@router.get("/drive/files", response_model=DriveFileListResponse)
def list_drive_files(
    parent_id: str | None = Query(default=None),
    page_size: int = Query(default=80, ge=1, le=100),
    page_token: str | None = Query(default=None),
    query: str | None = Query(default=None),
    collection: str = Query(default="my-drive"),
    current_user: CurrentUser = Depends(get_current_user),
) -> DriveFileListResponse:
    # Mirrors the Drive web app's left-rail collections. Every collection
    # except the trash itself excludes trashed items; only "my-drive"
    # navigates by folder.
    order_by = "folder,name_natural"
    if collection == "shared":
        query_parts = ["trashed = false", "sharedWithMe = true"]
        order_by = "sharedWithMeTime desc"
    elif collection == "recent":
        query_parts = [
            "trashed = false",
            "mimeType != 'application/vnd.google-apps.folder'",
        ]
        order_by = "viewedByMeTime desc"
    elif collection == "starred":
        query_parts = ["trashed = false", "starred = true"]
    elif collection == "trash":
        query_parts = ["trashed = true"]
    else:
        query_parts = ["trashed = false"]
        if parent_id:
            query_parts.append(f"'{_drive_query_literal(parent_id)}' in parents")
        else:
            query_parts.append("'root' in parents")
    if query:
        query_parts.append(f"name contains '{_drive_query_literal(query)}'")

    params: dict[str, Any] = {
        "pageSize": page_size,
        "supportsAllDrives": True,
        "includeItemsFromAllDrives": True,
        "orderBy": order_by,
        "q": " and ".join(query_parts),
    }
    if page_token:
        params["pageToken"] = page_token

    payload = _run_panel_gws(
        current_user.id,
        ["drive", "files", "list", "--params", json.dumps(params)],
    )
    files = [
        _drive_file_summary(item)
        for item in payload.get("files", [])
        if isinstance(item, Mapping) and item.get("id")
    ]

    return DriveFileListResponse(
        parent_id=parent_id,
        query=_clean_text(query) or None,
        files=files,
        next_page_token=_clean_text(str(payload.get("nextPageToken") or "")) or None,
    )


@router.get("/drive/about", response_model=DriveAboutResponse)
def get_drive_about(
    current_user: CurrentUser = Depends(get_current_user),
) -> DriveAboutResponse:
    payload = _run_panel_gws(
        current_user.id,
        ["drive", "about", "get", "--params", json.dumps({"fields": "storageQuota,user"})],
    )
    quota = payload.get("storageQuota") if isinstance(payload.get("storageQuota"), Mapping) else {}
    user = payload.get("user") if isinstance(payload.get("user"), Mapping) else {}
    return DriveAboutResponse(
        storage_used=_drive_size_bytes(quota.get("usage")),
        storage_in_drive=_drive_size_bytes(quota.get("usageInDrive")),
        storage_limit=_drive_size_bytes(quota.get("limit")),
        user_email=_clean_text(str(user.get("emailAddress") or "")) or None,
        user_name=_clean_text(str(user.get("displayName") or "")) or None,
        user_photo=_clean_text(str(user.get("photoLink") or "")) or None,
    )


_DRIVE_FILE_FIELDS = (
    "id,name,mimeType,modifiedTime,size,iconLink,thumbnailLink,webViewLink,"
    "parents,owners,starred,shared,trashed"
)
_DRIVE_UPLOAD_MAX_BYTES = 50 * 1024 * 1024


def _google_rest(
    user_id: str,
    method: str,
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    json_body: Mapping[str, Any] | None = None,
    content: bytes | None = None,
    content_type: str | None = None,
    access_token: str | None = None,
) -> dict[str, Any]:
    """Call a Google REST API directly with the user's OAuth token.

    Used for writes: the gws CLI's --params JSON cannot split body vs
    query (Drive updates, Gmail send raw), and uploads need a media body.
    Fan-out reads pass access_token so a page of parallel calls shares one
    token read instead of re-reading (and potentially race-refreshing) it
    per call.
    """
    token = access_token or _current_access_token(user_id)
    headers = {"Authorization": f"Bearer {token}"}
    if content_type:
        headers["Content-Type"] = content_type
    try:
        response = httpx.request(
            method,
            url,
            params=dict(params or {}),
            json=json_body,
            content=content,
            headers=headers,
            timeout=120,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Drive request failed: {type(exc).__name__}",
        ) from exc
    if response.status_code in (401, 403):
        raise HTTPException(
            status_code=response.status_code,
            detail="Google rejected the request. Try reconnecting your account.",
        )
    if response.status_code >= 400:
        detail = "Drive rejected the request."
        try:
            payload = response.json()
            detail = str(payload.get("error", {}).get("message") or detail)
        except ValueError:
            pass
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=detail)
    return response.json() if response.content else {}


@router.post("/drive/folders", response_model=DriveFileSummary)
def create_drive_folder(
    request: DriveFolderCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> DriveFileSummary:
    name = _clean_text(request.name) or "Untitled folder"
    metadata: dict[str, Any] = {
        "name": name,
        "mimeType": "application/vnd.google-apps.folder",
    }
    if request.parent_id:
        metadata["parents"] = [request.parent_id]
    payload = _google_rest(
        current_user.id,
        "POST",
        "https://www.googleapis.com/drive/v3/files",
        params={"supportsAllDrives": True, "fields": _DRIVE_FILE_FIELDS},
        json_body=metadata,
    )
    return _drive_file_summary(payload)


@router.post("/drive/files/{file_id}/trash", response_model=DriveFileSummary)
def trash_drive_file(
    file_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> DriveFileSummary:
    payload = _google_rest(
        current_user.id,
        "PATCH",
        f"https://www.googleapis.com/drive/v3/files/{quote(file_id)}",
        params={"supportsAllDrives": True, "fields": _DRIVE_FILE_FIELDS},
        json_body={"trashed": True},
    )
    return _drive_file_summary(payload)


@router.post("/drive/files/{file_id}/restore", response_model=DriveFileSummary)
def restore_drive_file(
    file_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> DriveFileSummary:
    payload = _google_rest(
        current_user.id,
        "PATCH",
        f"https://www.googleapis.com/drive/v3/files/{quote(file_id)}",
        params={"supportsAllDrives": True, "fields": _DRIVE_FILE_FIELDS},
        json_body={"trashed": False},
    )
    return _drive_file_summary(payload)


@router.post("/drive/upload", response_model=DriveFileSummary)
async def upload_drive_file(
    file: UploadFile = File(...),
    parent_id: str | None = Form(default=None),
    current_user: CurrentUser = Depends(get_current_user),
) -> DriveFileSummary:
    """Direct panel upload: the browser's bytes are forwarded to Drive in
    this same request and are never persisted server-side (Starlette spools
    the request body to a temp file that vanishes when the request ends).
    """
    data = await file.read(_DRIVE_UPLOAD_MAX_BYTES + 1)
    if len(data) > _DRIVE_UPLOAD_MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Files larger than 50 MB are not supported yet.",
        )
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The uploaded file is empty.")

    metadata: dict[str, Any] = {"name": file.filename or "Untitled"}
    if parent_id:
        metadata["parents"] = [parent_id]
    mime = file.content_type or "application/octet-stream"

    boundary = "gwiz-upload-3c1f9a"
    body = b"".join(
        [
            f"--{boundary}\r\n".encode(),
            b"Content-Type: application/json; charset=UTF-8\r\n\r\n",
            json.dumps(metadata).encode("utf-8"),
            f"\r\n--{boundary}\r\n".encode(),
            f"Content-Type: {mime}\r\n\r\n".encode(),
            data,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    payload = _google_rest(
        current_user.id,
        "POST",
        "https://www.googleapis.com/upload/drive/v3/files",
        params={"uploadType": "multipart", "supportsAllDrives": True, "fields": _DRIVE_FILE_FIELDS},
        content=body,
        content_type=f"multipart/related; boundary={boundary}",
    )
    return _drive_file_summary(payload)


@router.get("/drive/files/{file_id}", response_model=DriveFileDetail)
def get_drive_file(
    file_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> DriveFileDetail:
    payload = _run_panel_gws(
        current_user.id,
        [
            "drive",
            "files",
            "get",
            "--params",
            json.dumps({"fileId": file_id, "supportsAllDrives": True}),
        ],
    )
    return _drive_file_detail(payload)


@router.get("/generic/tasks/config", response_model=GenericPanelConfigResponse)
def get_tasks_panel_config(
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelConfigResponse:
    return GenericPanelConfigResponse(
        service="tasks",
        list_endpoint="/panels/generic/tasks/list",
        columns=[
            GenericPanelColumn(key="title", label="Task", primary=True),
            GenericPanelColumn(key="due", label="Due", format="date"),
            GenericPanelColumn(key="status", label="Status"),
        ],
        detail_endpoint="/panels/generic/tasks/{id}",
        detail_renderer="task",
    )


@router.get("/generic/docs/config", response_model=GenericPanelConfigResponse)
def get_docs_panel_config(
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelConfigResponse:
    return _generic_drive_panel_config("docs")


@router.get("/generic/docs/list", response_model=GenericPanelListResponse)
def list_docs_generic(
    query: str | None = Query(default=None),
    owner: str | None = Query(default=None),
    page_size: int = Query(default=80, ge=1, le=100),
    page_token: str | None = Query(default=None),
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelListResponse:
    return _list_generic_drive_files(
        current_user.id,
        service="docs",
        page_size=page_size,
        page_token=page_token,
        query=query,
        owner=owner,
    )


@router.get("/generic/docs/{file_id}", response_model=GenericPanelDetailResponse)
def get_docs_generic(
    file_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    return _get_generic_drive_file(current_user.id, service="docs", file_id=file_id)


@router.get("/generic/sheets/config", response_model=GenericPanelConfigResponse)
def get_sheets_panel_config(
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelConfigResponse:
    return _generic_drive_panel_config("sheets")


@router.get("/generic/sheets/list", response_model=GenericPanelListResponse)
def list_sheets_generic(
    query: str | None = Query(default=None),
    owner: str | None = Query(default=None),
    page_size: int = Query(default=80, ge=1, le=100),
    page_token: str | None = Query(default=None),
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelListResponse:
    return _list_generic_drive_files(
        current_user.id,
        service="sheets",
        page_size=page_size,
        page_token=page_token,
        query=query,
        owner=owner,
    )


@router.get("/generic/sheets/{file_id}", response_model=GenericPanelDetailResponse)
def get_sheets_generic(
    file_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    return _get_generic_drive_file(current_user.id, service="sheets", file_id=file_id)


@router.get("/generic/slides/config", response_model=GenericPanelConfigResponse)
def get_slides_panel_config(
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelConfigResponse:
    return _generic_drive_panel_config("slides")


@router.get("/generic/slides/list", response_model=GenericPanelListResponse)
def list_slides_generic(
    query: str | None = Query(default=None),
    owner: str | None = Query(default=None),
    page_size: int = Query(default=80, ge=1, le=100),
    page_token: str | None = Query(default=None),
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelListResponse:
    return _list_generic_drive_files(
        current_user.id,
        service="slides",
        page_size=page_size,
        page_token=page_token,
        query=query,
        owner=owner,
    )


@router.get("/generic/slides/{file_id}", response_model=GenericPanelDetailResponse)
def get_slides_generic(
    file_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    return _get_generic_drive_file(current_user.id, service="slides", file_id=file_id)


@router.post("/generic/{service}/files", response_model=GenericPanelDetailResponse)
def create_editor_file(
    service: str,
    request: EditorFileCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    """Create a blank Docs/Sheets/Slides file, like the editors' "Blank" tile."""
    spec = GENERIC_DRIVE_PANEL_SPECS.get(service)
    if not spec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown editor service.")

    payload = _google_rest(
        current_user.id,
        "POST",
        "https://www.googleapis.com/drive/v3/files",
        params={"supportsAllDrives": True, "fields": _DRIVE_FILE_FIELDS},
        json_body={"name": _clean_text(request.title) or spec["untitled"], "mimeType": spec["mime"]},
    )
    return GenericPanelDetailResponse(service=service, item=_generic_drive_detail(payload))


@router.get("/generic/people/config", response_model=GenericPanelConfigResponse)
def get_people_panel_config(
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelConfigResponse:
    return _people_panel_config()


def _people_query_match(row: Mapping[str, Any], lowered_query: str) -> bool:
    return any(
        lowered_query in str(row.get(key) or "").lower()
        for key in ("name", "email", "phone", "organization", "job_title")
    )


@router.get("/generic/people/list", response_model=GenericPanelListResponse)
def list_people_generic(
    collection_id: str | None = Query(default=None),
    query: str | None = Query(default=None),
    page_size: int = Query(default=80, ge=1, le=100),
    page_token: str | None = Query(default=None),
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelListResponse:
    trimmed_query = (query or "").strip()
    collection = collection_id if collection_id in {"contacts", "other", "directory"} else "contacts"

    if collection == "contacts":
        params: dict[str, Any] = {
            "resourceName": "people/me",
            "personFields": PEOPLE_LIST_FIELDS,
            "pageSize": page_size,
        }
        if page_token:
            params["pageToken"] = page_token
        payload = _run_panel_gws(
            current_user.id,
            ["people", "people", "connections", "list", "--params", json.dumps(params)],
        )
        people = payload.get("connections", [])
    elif collection == "other":
        params = {"readMask": PEOPLE_OTHER_FIELDS, "pageSize": page_size}
        if page_token:
            params["pageToken"] = page_token
        payload = _google_rest(
            current_user.id,
            "GET",
            f"{_PEOPLE_API_BASE}/otherContacts",
            params=params,
        )
        people = payload.get("otherContacts", [])
    else:
        params = {
            "readMask": PEOPLE_LIST_FIELDS,
            "sources": ["DIRECTORY_SOURCE_TYPE_DOMAIN_PROFILE", "DIRECTORY_SOURCE_TYPE_DOMAIN_CONTACT"],
            "pageSize": page_size,
        }
        if page_token:
            params["pageToken"] = page_token
        try:
            if trimmed_query:
                params["query"] = trimmed_query
                payload = _google_rest(
                    current_user.id,
                    "GET",
                    f"{_PEOPLE_API_BASE}/people:searchDirectoryPeople",
                    params=params,
                )
            else:
                payload = _google_rest(
                    current_user.id,
                    "GET",
                    f"{_PEOPLE_API_BASE}/people:listDirectoryPeople",
                    params=params,
                )
        except HTTPException as error:
            # Consumer accounts have no domain directory; contacts.google.com
            # simply hides the section, so show it empty instead of erroring.
            if "domain user" in str(error.detail).lower():
                payload = {}
            else:
                raise
        people = payload.get("people", [])

    rows = [
        _person_row(item)
        for item in people
        if isinstance(item, Mapping) and item.get("resourceName")
    ]
    # Directory search happens server-side; contacts/other are filtered here.
    if trimmed_query and collection != "directory":
        lowered_query = trimmed_query.lower()
        rows = [row for row in rows if _people_query_match(row, lowered_query)]
    rows.sort(key=lambda row: str(row.get("name") or "").lower())

    return GenericPanelListResponse(
        service="people",
        rows=rows,
        next_page_token=_clean_text(str(payload.get("nextPageToken") or "")) or None,
        active_collection_id=collection,
        collections=list(_PEOPLE_COLLECTIONS),
    )


@router.post("/generic/people/contacts", response_model=GenericPanelDetailResponse)
def create_person_contact(
    request: ContactCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    name = _clean_text(request.name)
    if not name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Contact name is required.")

    email = _clean_text(request.email)
    if email and not _EMAIL_ADDRESS_RE.match(email):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Invalid email address: {email}")

    given_name, _, family_name = name.partition(" ")
    body: dict[str, Any] = {"names": [{"givenName": given_name, "familyName": family_name.strip()}]}
    if email:
        body["emailAddresses"] = [{"value": email}]
    phone = _clean_text(request.phone)
    if phone:
        body["phoneNumbers"] = [{"value": phone}]
    organization = _clean_text(request.organization)
    if organization:
        body["organizations"] = [{"name": organization}]

    payload = _google_rest(
        current_user.id,
        "POST",
        f"{_PEOPLE_API_BASE}/people:createContact",
        params={"personFields": PEOPLE_DETAIL_FIELDS},
        json_body=body,
    )
    return GenericPanelDetailResponse(service="people", item=_person_detail(payload))


@router.delete("/generic/people/contacts/{person_id}")
def delete_person_contact(
    person_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict[str, str]:
    _google_rest(
        current_user.id,
        "DELETE",
        f"{_PEOPLE_API_BASE}/people/{quote(person_id)}:deleteContact",
    )
    return {"id": person_id}


@router.get("/generic/people/{person_id}", response_model=GenericPanelDetailResponse)
def get_person_generic(
    person_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    payload = _run_panel_gws(
        current_user.id,
        [
            "people",
            "people",
            "get",
            "--params",
            json.dumps({"resourceName": f"people/{person_id}", "personFields": PEOPLE_DETAIL_FIELDS}),
        ],
    )
    return GenericPanelDetailResponse(service="people", item=_person_detail(payload))


@router.get("/generic/classroom/config", response_model=GenericPanelConfigResponse)
def get_classroom_panel_config(
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelConfigResponse:
    return _classroom_panel_config()


@router.get("/generic/classroom/list", response_model=GenericPanelListResponse)
def list_classroom_courses_generic(
    query: str | None = Query(default=None),
    page_size: int = Query(default=80, ge=1, le=100),
    page_token: str | None = Query(default=None),
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelListResponse:
    params: dict[str, Any] = {"pageSize": page_size}
    if page_token:
        params["pageToken"] = page_token

    payload = _run_panel_gws(
        current_user.id,
        ["classroom", "courses", "list", "--params", json.dumps(params)],
    )
    rows = [
        _classroom_course_row(item)
        for item in payload.get("courses", [])
        if isinstance(item, Mapping) and item.get("id")
    ]
    if query:
        lowered_query = query.strip().lower()
        rows = [
            row
            for row in rows
            if lowered_query in str(row.get("name") or "").lower()
            or lowered_query in str(row.get("section") or "").lower()
            or lowered_query in str(row.get("owner_id") or "").lower()
        ]

    _enrich_courses_with_owner(current_user.id, rows)

    return GenericPanelListResponse(
        service="classroom",
        rows=rows,
        next_page_token=_clean_text(str(payload.get("nextPageToken") or "")) or None,
        collections=[],
    )


@router.get("/generic/classroom/{course_id}", response_model=GenericPanelDetailResponse)
def get_classroom_course_generic(
    course_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    payload = _run_panel_gws(
        current_user.id,
        ["classroom", "courses", "get", "--params", json.dumps({"id": course_id})],
    )
    detail = _classroom_course_detail(payload)

    announcements_payload = _safe_run_panel_gws(
        current_user.id,
        ["classroom", "courses", "announcements", "list", "--params", json.dumps({"courseId": course_id, "pageSize": 50})],
    )
    materials_payload = _safe_run_panel_gws(
        current_user.id,
        ["classroom", "courses", "courseWorkMaterials", "list", "--params", json.dumps({"courseId": course_id, "pageSize": 50})],
    )
    coursework_payload = _safe_run_panel_gws(
        current_user.id,
        ["classroom", "courses", "courseWork", "list", "--params", json.dumps({"courseId": course_id, "pageSize": 100})],
    )
    submissions_payload = _safe_run_panel_gws(
        current_user.id,
        [
            "classroom",
            "courses",
            "courseWork",
            "studentSubmissions",
            "list",
            "--params",
            json.dumps({"courseId": course_id, "courseWorkId": "-", "userId": "me", "pageSize": 200}),
        ],
    )

    submissions_by_coursework: dict[str, dict[str, Any]] = {}
    for submission in submissions_payload.get("studentSubmissions", []) or []:
        if not isinstance(submission, Mapping):
            continue
        coursework_id = _clean_text(str(submission.get("courseWorkId") or ""))
        if coursework_id:
            submissions_by_coursework[coursework_id] = dict(submission)

    coursework_rows: list[dict[str, Any]] = []
    total_assigned = 0.0
    total_max = 0.0
    for item in coursework_payload.get("courseWork", []) or []:
        if not isinstance(item, Mapping) or not item.get("id"):
            continue
        coursework_id = _clean_text(str(item.get("id") or ""))
        submission = submissions_by_coursework.get(coursework_id)
        coursework_rows.append(_classroom_coursework_row(item, submission))
        max_points = item.get("maxPoints")
        if isinstance(max_points, (int, float)) and submission is not None:
            graded = submission.get("assignedGrade")
            if isinstance(graded, (int, float)):
                total_assigned += float(graded)
                total_max += float(max_points)

    teachers_payload = _safe_run_panel_gws(
        current_user.id,
        ["classroom", "courses", "teachers", "list", "--params", json.dumps({"courseId": course_id, "pageSize": 50})],
    )
    students_payload = _safe_run_panel_gws(
        current_user.id,
        ["classroom", "courses", "students", "list", "--params", json.dumps({"courseId": course_id, "pageSize": 100})],
    )

    detail.update(
        {
            "teachers": [
                _classroom_person_row(item)
                for item in teachers_payload.get("teachers", []) or []
                if isinstance(item, Mapping)
            ],
            "students": [
                _classroom_person_row(item)
                for item in students_payload.get("students", []) or []
                if isinstance(item, Mapping)
            ],
            "stream": [
                _classroom_announcement_row(item)
                for item in announcements_payload.get("announcements", []) or []
                if isinstance(item, Mapping) and item.get("id")
            ],
            "materials": [
                _classroom_material_row(item)
                for item in materials_payload.get("courseWorkMaterial", []) or []
                if isinstance(item, Mapping) and item.get("id")
            ],
            "coursework": coursework_rows,
            "grade_summary": {
                "earned": round(total_assigned, 2) if total_max > 0 else None,
                "max": round(total_max, 2) if total_max > 0 else None,
            },
        }
    )

    return GenericPanelDetailResponse(service="classroom", item=detail)


@router.get("/generic/chat/config", response_model=GenericPanelConfigResponse)
def get_chat_panel_config(
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelConfigResponse:
    return _chat_panel_config()


@router.get("/generic/chat/list", response_model=GenericPanelListResponse)
def list_chat_spaces_generic(
    query: str | None = Query(default=None),
    page_size: int = Query(default=80, ge=1, le=100),
    page_token: str | None = Query(default=None),
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelListResponse:
    params: dict[str, Any] = {"pageSize": page_size}
    if page_token:
        params["pageToken"] = page_token

    payload = _run_panel_gws(
        current_user.id,
        ["chat", "spaces", "list", "--params", json.dumps(params)],
    )
    rows = [
        _chat_space_row(item)
        for item in payload.get("spaces", [])
        if isinstance(item, Mapping) and item.get("name")
    ]

    # Direct messages come back with no displayName; label them with the other
    # member, like chat.google.com does. Best-effort with a lookup cap so one
    # broken space (or a huge DM backlog) can't stall the whole rail.
    unlabeled_dms = [
        row
        for row in rows
        if row.get("space_type") == "DIRECT_MESSAGE" and row.get("display_name") == "Unnamed space"
    ]
    if unlabeled_dms:
        try:
            self_person_id = _chat_self_person_id(current_user.id)
            # The spaces.list call above already refreshed the token if it
            # was stale, so the fan-out below can share one read of it.
            access_token = _current_access_token(current_user.id)

            def fetch_partner(row: dict[str, Any]) -> tuple[dict[str, Any], ChatSpaceMember] | None:
                try:
                    members = _chat_member_rows(
                        current_user.id,
                        str(row["id"]),
                        self_person_id,
                        resolve_names=False,
                        access_token=access_token,
                    )
                except HTTPException:
                    return None
                other = _chat_other_member(members)
                return (row, other) if other else None

            lookups = unlabeled_dms[:20]
            with ThreadPoolExecutor(max_workers=min(10, len(lookups))) as pool:
                partners = [partner for partner in pool.map(fetch_partner, lookups) if partner]
            # One People lookup for every DM partner instead of one per space.
            resolved = _people_names_by_id(
                current_user.id,
                [other.user_id for _, other in partners if not other.display_name],
                access_token=access_token,
            )
            for row, other in partners:
                name = other.display_name or resolved.get(other.user_id)
                if name:
                    row["display_name"] = name
                    row["dm_partner"] = name
        except HTTPException:
            pass

    if query:
        lowered_query = query.strip().lower()
        rows = [
            row
            for row in rows
            if lowered_query in str(row.get("display_name") or "").lower()
            or lowered_query in str(row.get("space_type") or "").lower()
        ]

    return GenericPanelListResponse(
        service="chat",
        rows=rows,
        next_page_token=_clean_text(str(payload.get("nextPageToken") or "")) or None,
        collections=[],
    )


@router.get("/generic/chat/{space_id}", response_model=GenericPanelDetailResponse)
def get_chat_space_generic(
    space_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    payload = _run_panel_gws(
        current_user.id,
        ["chat", "spaces", "get", "--params", json.dumps({"name": f"spaces/{space_id}"})],
    )
    return GenericPanelDetailResponse(service="chat", item=_chat_space_detail(payload))


@router.get("/chat/spaces/{space_id}/messages", response_model=ChatSpaceMessagesResponse)
def list_chat_space_messages(
    space_id: str,
    page_size: int = Query(default=60, ge=1, le=100),
    current_user: CurrentUser = Depends(get_current_user),
) -> ChatSpaceMessagesResponse:
    self_person_id = _chat_self_person_id(current_user.id)
    members = _chat_member_rows(current_user.id, space_id, self_person_id)

    space_payload = _google_rest(
        current_user.id,
        "GET",
        f"{_CHAT_API_BASE}/spaces/{quote(space_id, safe='')}",
    )
    display_name = _clean_text(str(space_payload.get("displayName") or "")) or None
    space_type = _clean_text(str(space_payload.get("spaceType") or "")) or None
    if not display_name and space_type == "DIRECT_MESSAGE":
        other = _chat_other_member(members)
        display_name = other.display_name if other else None

    messages_payload = _google_rest(
        current_user.id,
        "GET",
        f"{_CHAT_API_BASE}/spaces/{quote(space_id, safe='')}/messages",
        params={"pageSize": page_size, "orderBy": "createTime desc"},
    )
    name_by_user = {member.user_id: member.display_name or "" for member in members if member.display_name}
    messages = [
        _chat_message_row(item, name_by_user, self_person_id)
        for item in reversed(messages_payload.get("messages") or [])
        if isinstance(item, Mapping) and item.get("name")
    ]

    return ChatSpaceMessagesResponse(
        space_id=space_id,
        display_name=display_name,
        space_type=space_type,
        members=members,
        messages=messages,
    )


@router.post("/chat/spaces/{space_id}/messages", response_model=ChatMessageItem)
def send_chat_space_message(
    space_id: str,
    request: ChatMessageSendRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> ChatMessageItem:
    text = _clean_multiline(request.text)
    if not text:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Message text is required.")

    payload = _google_rest(
        current_user.id,
        "POST",
        f"{_CHAT_API_BASE}/spaces/{quote(space_id, safe='')}/messages",
        json_body={"text": text},
    )
    message = _chat_message_row(payload, {}, "")
    message.is_self = True
    return message


@router.get("/generic/tasks/list", response_model=GenericPanelListResponse)
def list_tasks_generic(
    collection_id: str | None = Query(default=None),
    tasklist_id: str | None = Query(default=None),
    query: str | None = Query(default=None),
    page_size: int = Query(default=80, ge=1, le=100),
    page_token: str | None = Query(default=None),
    include_completed: bool = Query(default=True),
    show_hidden: bool = Query(default=False),
    show_deleted: bool = Query(default=False),
    show_assigned: bool = Query(default=True),
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelListResponse:
    tasklists_payload = _run_panel_gws(current_user.id, ["tasks", "tasklists", "list"])
    collections = [
        _task_collection(tasklist)
        for tasklist in tasklists_payload.get("items", [])
        if isinstance(tasklist, Mapping) and tasklist.get("id")
    ]

    if not collections:
        return GenericPanelListResponse(service="tasks", rows=[])

    requested_collection_id = collection_id or tasklist_id
    active_tasklist_id = (
        requested_collection_id
        if any(collection.id == requested_collection_id for collection in collections)
        else collections[0].id
    )
    active_tasklist_title = next(
        (collection.label for collection in collections if collection.id == active_tasklist_id),
        collections[0].label,
    )

    params: dict[str, Any] = {
        "tasklist": active_tasklist_id,
        "maxResults": page_size,
        "showCompleted": include_completed,
        "showHidden": show_hidden,
        "showDeleted": show_deleted,
        "showAssigned": show_assigned,
    }
    if page_token:
        params["pageToken"] = page_token

    listing = _run_panel_gws(
        current_user.id,
        ["tasks", "tasks", "list", "--params", json.dumps(params)],
    )

    rows = [
        _task_row(task, active_tasklist_id, active_tasklist_title)
        for task in listing.get("items", [])
        if isinstance(task, Mapping) and task.get("id")
    ]

    if query:
        lowered_query = query.strip().lower()
        rows = [
            row
            for row in rows
            if lowered_query in str(row.get("title") or "").lower()
            or lowered_query in str(row.get("notes") or "").lower()
        ]

    return GenericPanelListResponse(
        service="tasks",
        rows=rows,
        next_page_token=_clean_text(str(listing.get("nextPageToken") or "")) or None,
        active_collection_id=active_tasklist_id,
        collections=collections,
    )


@router.get("/generic/tasks/{task_id}", response_model=GenericPanelDetailResponse)
def get_task_generic(
    task_id: str,
    collection_id: str | None = Query(default=None),
    tasklist_id: str | None = Query(default=None),
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    resolved_tasklist_id = collection_id or tasklist_id
    if not resolved_tasklist_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Collection id is required.")

    tasklists_payload = _run_panel_gws(current_user.id, ["tasks", "tasklists", "list"])
    collections = {
        str(tasklist.get("id") or ""): _clean_text(str(tasklist.get("title") or "")) or "Untitled list"
        for tasklist in tasklists_payload.get("items", [])
        if isinstance(tasklist, Mapping) and tasklist.get("id")
    }
    if resolved_tasklist_id not in collections:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task list not found.")

    detail = _run_panel_gws(
        current_user.id,
        [
            "tasks",
            "tasks",
            "get",
            "--params",
            json.dumps({"tasklist": resolved_tasklist_id, "task": task_id}),
        ],
    )
    return GenericPanelDetailResponse(
        service="tasks",
        item=_task_detail(detail, resolved_tasklist_id, collections[resolved_tasklist_id]),
    )


_TASKS_API_BASE = "https://tasks.googleapis.com/tasks/v1"
_TASK_DUE_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@router.post("/tasks/lists", response_model=GenericPanelCollection)
def create_task_list(
    request: TaskListCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelCollection:
    title = _clean_text(request.title)
    if not title:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="List title is required.")

    payload = _google_rest(
        current_user.id,
        "POST",
        f"{_TASKS_API_BASE}/users/@me/lists",
        json_body={"title": title},
    )
    return _task_collection(payload)


@router.post("/tasks/lists/{tasklist_id}/tasks", response_model=GenericPanelDetailResponse)
def create_task(
    tasklist_id: str,
    request: TaskCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    title = _clean_text(request.title)
    if not title:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Task title is required.")

    body: dict[str, Any] = {"title": title}
    notes = _clean_multiline(request.notes)
    if notes:
        body["notes"] = notes
    due = _clean_text(request.due)
    if due:
        # The Tasks API stores due as a date; the time portion is discarded.
        if not _TASK_DUE_DATE_RE.match(due):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Due date must be YYYY-MM-DD.")
        body["due"] = f"{due}T00:00:00.000Z"

    payload = _google_rest(
        current_user.id,
        "POST",
        f"{_TASKS_API_BASE}/lists/{quote(tasklist_id, safe='')}/tasks",
        json_body=body,
    )
    return GenericPanelDetailResponse(service="tasks", item=_task_row(payload, tasklist_id, ""))


@router.post("/tasks/lists/{tasklist_id}/tasks/{task_id}/status", response_model=GenericPanelDetailResponse)
def set_task_status(
    tasklist_id: str,
    task_id: str,
    request: TaskStatusRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> GenericPanelDetailResponse:
    payload = _google_rest(
        current_user.id,
        "PATCH",
        f"{_TASKS_API_BASE}/lists/{quote(tasklist_id, safe='')}/tasks/{quote(task_id, safe='')}",
        json_body={"status": "completed" if request.completed else "needsAction"},
    )
    return GenericPanelDetailResponse(service="tasks", item=_task_row(payload, tasklist_id, ""))


@router.delete("/tasks/lists/{tasklist_id}/tasks/{task_id}")
def delete_task(
    tasklist_id: str,
    task_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict[str, str]:
    _google_rest(
        current_user.id,
        "DELETE",
        f"{_TASKS_API_BASE}/lists/{quote(tasklist_id, safe='')}/tasks/{quote(task_id, safe='')}",
    )
    return {"id": task_id}
