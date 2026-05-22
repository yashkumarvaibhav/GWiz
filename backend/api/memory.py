from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from backend.persistence.db import (
    MEMORY_MAX_ENTRIES_PER_USER,
    MEMORY_MAX_KEY_CHARS,
    delete_memory_entry,
    get_memory_entry,
    list_memory_entries,
    upsert_memory_entry,
)
from backend.dependencies import CurrentUser, get_current_user
from backend.models.schemas import MemoryEntry, MemoryListResponse, UpsertMemoryRequest


router = APIRouter(prefix="/memory", tags=["memory"])


def _row_to_entry(row) -> MemoryEntry:
    return MemoryEntry(
        key=str(row["key"]),
        value=str(row["value"]),
        pinned=bool(row["pinned"]),
        source=str(row["source"]),
        updated_at=str(row["updated_at"]),
    )


@router.get("", response_model=MemoryListResponse)
def read_memory(current_user: CurrentUser = Depends(get_current_user)) -> MemoryListResponse:
    rows = list_memory_entries(current_user.id)
    entries = [_row_to_entry(r) for r in rows]
    return MemoryListResponse(entries=entries, total=len(entries), cap=MEMORY_MAX_ENTRIES_PER_USER)


@router.put("/{key:path}", response_model=MemoryEntry)
def upsert_memory(
    key: str,
    payload: UpsertMemoryRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> MemoryEntry:
    """User-initiated memory write. Source is hard-coded to 'user' here so
    the route can't be tricked into impersonating an LLM-sourced entry —
    the chat-engine `remember` tool uses the DB helper directly with
    source='llm'."""
    if not key or not key.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="key is required")
    if len(key) > MEMORY_MAX_KEY_CHARS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"key exceeds {MEMORY_MAX_KEY_CHARS} characters",
        )
    try:
        row = upsert_memory_entry(
            user_id=current_user.id,
            key=key,
            value=payload.value,
            pinned=payload.pinned,
            source="user",
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _row_to_entry(row)


@router.delete("/{key:path}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(
    key: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    existing = get_memory_entry(current_user.id, key)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="memory key not found")
    delete_memory_entry(current_user.id, key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
