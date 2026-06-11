"""Staging endpoints for agent-mediated attachments.

These exist only for the chat flow: the user attaches a file in the
composer, the agent later hands it to a Workspace service (Drive today).
Direct panel uploads bypass staging entirely (see /panels/drive/upload).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel

from backend.dependencies import CurrentUser, get_current_user
from backend.services.uploads_store import (
    MAX_UPLOAD_BYTES,
    delete_upload,
    list_staged_uploads,
    purge_expired_uploads,
    stage_upload,
)

router = APIRouter(prefix="/uploads", tags=["uploads"])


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
            detail="Attachments larger than 50 MB are not supported yet.",
        )
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The attached file is empty.")
    record = stage_upload(
        current_user.id,
        file.filename or "attachment",
        file.content_type or "application/octet-stream",
        data,
    )
    return StagedUpload(**record)


@router.get("", response_model=list[StagedUpload])
def list_uploads(current_user: CurrentUser = Depends(get_current_user)) -> list[StagedUpload]:
    purge_expired_uploads()
    return [StagedUpload(**record) for record in list_staged_uploads(current_user.id)]


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_upload(
    upload_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> None:
    if not delete_upload(current_user.id, upload_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found.")
