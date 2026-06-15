"""Staging endpoints for agent-mediated attachments.

These exist only for the chat flow: the user attaches a file in the
composer, the agent later hands it to a Workspace service (Drive today).
Direct panel uploads bypass staging entirely (see /panels/drive/upload).
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel

from backend.dependencies import CurrentUser, get_current_user
from backend.services.uploads_store import (
    MAX_UPLOAD_BYTES,
    UploadQuotaError,
    delete_upload,
    get_readable_upload,
    list_staged_uploads,
    purge_expired_uploads,
    read_staged_bytes,
    stage_upload,
)

router = APIRouter(prefix="/uploads", tags=["uploads"])

_MAX_UPLOAD_MB = MAX_UPLOAD_BYTES // (1024 * 1024)
_MIME_RE = re.compile(r"^[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+$")
# Only types that can't run script as a navigated document are served inline;
# everything else downloads. Mirrors the Gmail attachment policy in
# backend/api/panels.py — SVG is deliberately excluded.
_INLINE_MIMES = {"application/pdf"}


class StagedUpload(BaseModel):
    id: str
    filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    status: str
    created_at: str
    expires_at: str


@router.post("", response_model=StagedUpload)
async def create_upload(
    file: UploadFile = File(...),
    current_user: CurrentUser = Depends(get_current_user),
) -> StagedUpload:
    purge_expired_uploads()
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Attachments larger than {_MAX_UPLOAD_MB} MB are not supported.",
        )
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The attached file is empty.")
    try:
        record = stage_upload(
            current_user.id,
            file.filename or "attachment",
            file.content_type or "application/octet-stream",
            data,
        )
    except UploadQuotaError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=exc.detail) from exc
    return StagedUpload(**record)


@router.get("", response_model=list[StagedUpload])
def list_uploads(current_user: CurrentUser = Depends(get_current_user)) -> list[StagedUpload]:
    purge_expired_uploads()
    return [StagedUpload(**record) for record in list_staged_uploads(current_user.id)]


def _content_headers(record: dict) -> tuple[str, dict[str, str]]:
    media_type = record["mime_type"].lower() if _MIME_RE.match(record["mime_type"] or "") else "application/octet-stream"
    # ASCII-only allowlist: HTTP headers are Latin-1, and a Unicode-aware \w
    # would let non-encodable filenames (CJK, emoji) into Content-Disposition
    # and crash Starlette's header encoding.
    safe_name = re.sub(r"[^A-Za-z0-9_. ()+-]", "_", record["filename"] or "").strip()[:120] or "attachment"
    inline = (media_type.startswith("image/") and media_type != "image/svg+xml") or media_type in _INLINE_MIMES
    headers = {
        "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{safe_name}"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    # PDFs are exempt: the sandbox directive breaks some built-in PDF viewers.
    if media_type != "application/pdf":
        headers["Content-Security-Policy"] = "sandbox"
    return media_type, headers


# HEAD is supported so the client can cheaply probe availability before opening
# a tab; FastAPI's @router.get would reject HEAD with 405. The HEAD path checks
# metadata only and never reads the bytes.
@router.api_route("/{upload_id}/content", methods=["GET", "HEAD"])
def get_upload_content(
    upload_id: str,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    """Serve a staged attachment's bytes so a chat attachment chip is viewable.

    Returns 410 once the bytes are gone — expired, purged, deleted, or simply
    not the caller's — so the client shows one friendly "not kept past 24 h"
    message without revealing whether some other user's id exists.
    """
    gone = HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="This file is no longer available. Uploaded files aren't kept after 24 hours.",
    )
    # HEAD only needs the metadata; GET goes straight to read_staged_bytes
    # (which validates readability itself) so we don't look the row up twice.
    if request.method == "HEAD":
        record = get_readable_upload(current_user.id, upload_id)
        if record is None:
            raise gone
        media_type, headers = _content_headers(record)
        return Response(status_code=status.HTTP_200_OK, media_type=media_type, headers=headers)
    result = read_staged_bytes(current_user.id, upload_id)
    if result is None:
        raise gone
    record, raw = result
    media_type, headers = _content_headers(record)
    return Response(content=raw, media_type=media_type, headers=headers)


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_upload(
    upload_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> None:
    if not delete_upload(current_user.id, upload_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found.")
