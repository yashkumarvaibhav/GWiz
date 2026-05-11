from __future__ import annotations

import base64
import html
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any, Mapping

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.chat_engine import gws_exec
from app.dependencies import CurrentUser, get_current_user
from app.schemas import (
    CalendarEventAttendee,
    CalendarEventDetail,
    CalendarEventListResponse,
    CalendarEventSummary,
    DriveFileDetail,
    DriveFileListResponse,
    DriveFileSummary,
    DriveOwner,
    GenericPanelCollection,
    GenericPanelColumn,
    GenericPanelConfigResponse,
    GenericPanelDetailResponse,
    GenericPanelListResponse,
    GmailThreadDetail,
    GmailThreadListResponse,
    GmailThreadMessage,
    GmailThreadSummary,
)


router = APIRouter(prefix="/panels", tags=["panels"])


DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"
GOOGLE_DOC_MIME = "application/vnd.google-apps.document"
GOOGLE_SHEET_MIME = "application/vnd.google-apps.spreadsheet"
GOOGLE_SLIDES_MIME = "application/vnd.google-apps.presentation"
PEOPLE_LIST_FIELDS = "names,emailAddresses,organizations,phoneNumbers"
PEOPLE_DETAIL_FIELDS = "names,emailAddresses,organizations,phoneNumbers,biographies,photos"
GENERIC_DRIVE_PANEL_SPECS: dict[str, dict[str, str]] = {
    "docs": {"mime": GOOGLE_DOC_MIME, "primary_label": "Document"},
    "sheets": {"mime": GOOGLE_SHEET_MIME, "primary_label": "Sheet"},
    "slides": {"mime": GOOGLE_SLIDES_MIME, "primary_label": "Presentation"},
}


def _clean_text(value: str | None) -> str:
    if not value:
        return ""

    cleaned = html.unescape(value)
    cleaned = re.sub(r"[\u200b-\u200f\ufeff\u034f]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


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


def _collect_inline_attachments(
    user_id: str,
    message_id: str,
    part: Mapping[str, Any],
    attachments: dict[str, str],
) -> None:
    current_mime = _clean_text(str(part.get("mimeType") or "")).lower()
    headers = _part_headers(part)
    body = part.get("body") or {}
    data = body.get("data") if isinstance(body, Mapping) else None
    attachment_id = body.get("attachmentId") if isinstance(body, Mapping) else None
    content_id = _clean_text(headers.get("content-id")).strip("<>")

    if not data and attachment_id:
        data = _fetch_attachment_data(user_id, message_id, str(attachment_id))

    if content_id and isinstance(data, str) and current_mime.startswith("image/"):
        attachments[content_id] = f"data:{current_mime};base64,{data}"

    for child in part.get("parts") or []:
        if isinstance(child, Mapping):
            _collect_inline_attachments(user_id, message_id, child, attachments)


def _replace_cid_sources(html_body: str, attachments: Mapping[str, str]) -> str:
    if not attachments:
        return html_body

    def replace(match: re.Match[str]) -> str:
        cid = _clean_text(match.group(1)).strip("<>")
        return attachments.get(cid, match.group(0))

    return re.sub(r"cid:([^\"'>]+)", replace, html_body, flags=re.IGNORECASE)


def _extract_message_html(user_id: str, message: Mapping[str, Any]) -> str | None:
    payload = message.get("payload") or {}
    if not isinstance(payload, Mapping):
        return None

    html_text = _find_body_text(payload, "text/html")
    if not html_text:
        return None

    attachments: dict[str, str] = {}
    _collect_inline_attachments(user_id, str(message.get("id") or ""), payload, attachments)
    return _replace_cid_sources(html_text, attachments)


def _run_panel_gws(user_id: str, argv: list[str]) -> dict[str, Any]:
    try:
        execution = gws_exec(argv, user_id)
    except Exception as exc:
        message = _clean_text(str(exc)) or "Unable to load Workspace panel data."
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=message) from exc

    if execution.exit_code != 0:
        detail = "Unable to load Workspace panel data."
        status_code = status.HTTP_502_BAD_GATEWAY

        if isinstance(execution.result_json, dict):
            error_payload = execution.result_json.get("error")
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
                    _clean_text(str(execution.result_json.get("stderr") or ""))
                    or _clean_text(str(execution.result_json.get("raw") or ""))
                    or detail
                )

        if status_code == status.HTTP_403_FORBIDDEN and "scope" in detail.lower():
            detail = f"{detail} Grant the required Google Workspace access and retry."

        raise HTTPException(status_code=status_code, detail=detail)

    if not isinstance(execution.result_json, dict):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Unable to load Workspace panel data.")

    return execution.result_json


