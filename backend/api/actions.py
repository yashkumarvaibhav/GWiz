"""/actions — the proactive "what needs you" surface (feat/actions-tab).

Phase 2 lands the read + mutate-status endpoints (GET list, GET one, PATCH).
The background scan (POST /actions/scan), per-item refine and at-most-once
execute land in later phases; GET already returns the scan status envelope so
the frontend has a stable contract.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from backend.dependencies import CurrentUser, get_current_user
from backend.models.schemas import (
    ActionDraft,
    ActionItemModel,
    ActionListResponse,
    ScanStatusResponse,
    UpdateActionRequest,
)
from backend.persistence import action_items as store
from backend.persistence.action_items import ActionItem, ActionScan, CompletionReason
from backend.services.action_scanner import run_scan_work

router = APIRouter(prefix="/actions", tags=["actions"])

DEFAULT_SOURCE = "gmail"

# Kinds that are read-only when completed default to 'read'; everything else a
# user "tackles" manually. (A reply that is sent is completed with 'sent' by the
# execute path, not here.)
_READ_KINDS = {"announcement", "bulk_digest"}


def _to_model(item: ActionItem) -> ActionItemModel:
    context = json.loads(item["context_json"]) if item.get("context_json") else None
    draft_raw = json.loads(item["draft_json"]) if item.get("draft_json") else None
    chat = json.loads(item["chat_json"]) if item.get("chat_json") else []
    return ActionItemModel(
        id=item["id"],
        source=item["source"],
        source_key=item["source_key"],
        thread_id=item.get("thread_id"),
        anchor_message_id=item.get("anchor_message_id"),
        fingerprint=item.get("fingerprint"),
        kind=item["kind"],
        status=item["status"],
        completion_reason=item.get("completion_reason"),
        title=item["title"],
        summary=item.get("summary"),
        urgency=item.get("urgency"),
        context=context,
        ai_draft=item.get("ai_draft"),
        draft=ActionDraft.model_validate(draft_raw) if draft_raw else None,
        chat=chat,
        exec_status=item.get("exec_status") or "idle",
        sent_message_id=item.get("sent_message_id"),
        exec_error=item.get("exec_error"),
        source_last_ts=item.get("source_last_ts"),
        created_at=item["created_at"],
        updated_at=item["updated_at"],
        completed_at=item.get("completed_at"),
    )


def _scan_to_model(scan: ActionScan | None) -> ScanStatusResponse:
    if scan is None:
        return ScanStatusResponse(status="idle")
    return ScanStatusResponse(
        status=scan.get("status") or "idle",
        processed_through=scan.get("processed_through"),
        last_error=scan.get("last_error"),
        found_count=scan.get("found_count") or 0,
        started_at=scan.get("started_at"),
        finished_at=scan.get("finished_at"),
    )


def _default_completion_reason(kind: str) -> CompletionReason:
    return "read" if kind in _READ_KINDS else "tackled"


@router.get("", response_model=ActionListResponse)
def list_actions(
    source: str | None = Query(default=None),
    current_user: CurrentUser = Depends(get_current_user),
) -> ActionListResponse:
    items = store.list_action_items(current_user.id, source=source)
    pending = [_to_model(i) for i in items if i["status"] == "pending"]
    completed = [_to_model(i) for i in items if i["status"] == "completed"]
    scan = store.get_scan(current_user.id, source or DEFAULT_SOURCE)
    return ActionListResponse(pending=pending, completed=completed, scan=_scan_to_model(scan))


@router.post("/scan", response_model=ScanStatusResponse, status_code=status.HTTP_202_ACCEPTED)
def start_scan(
    background: BackgroundTasks,
    current_user: CurrentUser = Depends(get_current_user),
) -> ScanStatusResponse:
    """Kick a background Gmail scan. Idempotent: if a scan already holds the
    lease, returns its status without starting another. The lease flips to
    'running' synchronously here so the first status poll reflects it."""
    scan = store.acquire_scan_lease(current_user.id, DEFAULT_SOURCE)
    if scan is not None:
        background.add_task(run_scan_work, current_user.id, current_user.email)
    else:
        scan = store.get_scan(current_user.id, DEFAULT_SOURCE)
    return _scan_to_model(scan)


@router.get("/scan/status", response_model=ScanStatusResponse)
def scan_status(current_user: CurrentUser = Depends(get_current_user)) -> ScanStatusResponse:
    return _scan_to_model(store.get_scan(current_user.id, DEFAULT_SOURCE))


@router.get("/{action_id}", response_model=ActionItemModel)
def get_action(
    action_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> ActionItemModel:
    item = store.get_action_item_for_user(action_id, current_user.id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="action not found")
    return _to_model(item)


@router.patch("/{action_id}", response_model=ActionItemModel)
def update_action(
    action_id: str,
    payload: UpdateActionRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> ActionItemModel:
    """Persist a user edit to an action: save a draft, mark it
    completed (read/tackled), or reopen it. Sending a reply is the execute
    endpoint's job, not this one."""
    item = store.get_action_item_for_user(action_id, current_user.id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="action not found")

    if payload.draft is not None:
        store.save_draft(action_id, draft=payload.draft.model_dump())

    if payload.status == "completed":
        reason = payload.completion_reason or _default_completion_reason(item["kind"])
        if reason == "sent":
            # 'sent' is reserved for the execute path so the audit trail stays honest.
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="completion_reason 'sent' is only set by sending a reply",
            )
        store.mark_completed(action_id, reason=reason)
    elif payload.status == "pending":
        store.reopen_action_item(action_id)

    updated = store.get_action_item_for_user(action_id, current_user.id)
    assert updated is not None  # we just updated it
    return _to_model(updated)
