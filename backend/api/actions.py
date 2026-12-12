"""/actions — the proactive "what needs you" surface (feat/actions-tab).

Implements listing, status updates, background scans, reply refinement,
at-most-once execution, Gmail thread insights, and per-thread actions. List
responses include the scan status envelope so the frontend has a stable
contract.
"""

from __future__ import annotations

import json
import threading

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from backend.api.panels import _run_panel_gws, _send_gmail_email, _thread_detail
from backend.core.action_classifier import ActionClassifierUnavailable, refine_reply, summarize_thread
from backend.dependencies import CurrentUser, get_current_user
from backend.models.schemas import (
    ActionDraft,
    ActionItemModel,
    ActionListResponse,
    ExecuteActionRequest,
    ExecuteActionResponse,
    GmailInsightResponse,
    GmailSendRequest,
    RefineRequest,
    RefineResponse,
    ScanStatusResponse,
    ThreadActionsResponse,
    UpdateActionRequest,
)
from backend.persistence import action_items as store
from backend.persistence.action_items import ActionItem, ActionScan, CompletionReason
from backend.persistence.db import get_user_identity
from backend.services.usage import usage
from backend.services.action_scanner import derive_thread_actions, run_scan_work

router = APIRouter(prefix="/actions", tags=["actions"])

DEFAULT_SOURCE = "gmail"

# Kinds that are read-only when completed default to 'read'; everything else a
# user "tackles" manually. (A reply that is sent is completed with 'sent' by the
# execute path, not here.)
_READ_KINDS = {"announcement", "bulk_digest"}

# Small in-memory cache of Gmail thread insights, keyed by (user_id, thread_id),
# invalidated when the thread's message count changes — avoids an LLM call every
# time the reader re-opens the same thread.
_INSIGHT_CACHE: dict[tuple[str, str], tuple[int, GmailInsightResponse]] = {}
_INSIGHT_CACHE_MAX = 200
_insight_cache_lock = threading.Lock()


def invalidate_gmail_insights(user_id: str) -> None:
    with _insight_cache_lock:
        for key in [key for key in _INSIGHT_CACHE if key[0] == user_id]:
            del _INSIGHT_CACHE[key]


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
    usage(current_user.id, require_budget=True)
    scan = store.acquire_scan_lease(current_user.id, DEFAULT_SOURCE)
    if scan is not None:
        background.add_task(
            run_scan_work, current_user.id, current_user.email, scan["started_at"]
        )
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


def _find_sent_by_message_id(user_id: str, message_id: str) -> str | None:
    """Look in SENT for a message we stamped with this Message-ID, so an
    ambiguous send can be reconciled instead of resent."""
    search_id = message_id.strip().strip("<>")
    try:
        payload = _run_panel_gws(
            user_id,
            ["gmail", "users", "messages", "list", "--params",
             json.dumps({
                 "userId": "me",
                 "labelIds": ["SENT"],
                 "q": f"rfc822msgid:{search_id}",
             })],
        )
    except Exception:
        return None
    messages = payload.get("messages") or []
    if messages and isinstance(messages[0], dict) and messages[0].get("id"):
        return str(messages[0]["id"])
    return None


@router.post("/{action_id}/refine", response_model=RefineResponse)
def refine_action(
    action_id: str,
    payload: RefineRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> RefineResponse:
    """Rewrite a reply draft per the user's natural-language instruction and
    record the exchange in the per-item transcript."""
    item = store.get_action_item_for_user(action_id, current_user.id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="action not found")
    if item["kind"] != "reply_needed":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only reply items can be refined.")
    if item["status"] == "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Completed actions cannot be refined.",
        )
    draft = json.loads(item["draft_json"]) if item.get("draft_json") else {}
    context = json.loads(item["context_json"]) if item.get("context_json") else {}
    current_body = draft.get("body") or item.get("ai_draft") or ""
    try:
        usage(current_user.id, charge=True)
        new_body = refine_reply(
            thread_excerpt=str(context.get("snippet") or ""),
            current_draft=current_body,
            instruction=payload.instruction,
        )
    except ActionClassifierUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="No language model is configured.") from exc
    store.append_chat(action_id, role="user", content=payload.instruction)
    store.append_chat(action_id, role="assistant", content=new_body)
    updated = store.set_refined_draft(action_id, ai_draft=new_body, draft={**draft, "body": new_body})
    assert updated is not None
    return RefineResponse(item=_to_model(updated))


@router.post("/{action_id}/execute", response_model=ExecuteActionResponse)
def execute_action(
    action_id: str,
    payload: ExecuteActionRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> ExecuteActionResponse:
    """Send the reply for a reply_needed item, **at most once**: an atomic
    idle/failed->executing claim, a deterministic Message-ID, and a SENT
    reconciliation check guard against double sends on retries/timeouts."""
    item = store.get_action_item_for_user(action_id, current_user.id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="action not found")
    if item["kind"] != "reply_needed":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only reply items can be sent.")
    if item["exec_status"] == "sent":
        return ExecuteActionResponse(item=_to_model(item), sent_message_id=item.get("sent_message_id"), already_executed=True)
    if item["status"] == "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Completed actions cannot be sent.",
        )

    message_id = f"<gwiz-{item['id']}@actions.gwiz>"
    claimed = store.begin_execute(action_id, idempotency_key=payload.idempotency_key, outgoing_message_id=message_id)
    if claimed is None:
        # Another in-flight send (or an already-sent row) owns it — never twice.
        current = store.get_action_item_for_user(action_id, current_user.id) or item
        if current["status"] == "completed" and current["exec_status"] != "sent":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Completed actions cannot be sent.",
            )
        return ExecuteActionResponse(
            item=_to_model(current), sent_message_id=current.get("sent_message_id"), already_executed=True
        )

    draft = json.loads(claimed["draft_json"]) if claimed.get("draft_json") else {}
    send_request = GmailSendRequest(
        to=draft.get("to") or [],
        cc=draft.get("cc") or [],
        bcc=draft.get("bcc") or [],
        subject=draft.get("subject") or "",
        body_text=draft.get("body") or "",
        thread_id=claimed.get("thread_id"),
        in_reply_to=draft.get("in_reply_to"),
        references=draft.get("references"),
    )
    try:
        response = _send_gmail_email(current_user.id, send_request, [], message_id=message_id)
    except Exception as exc:
        # Reconcile before declaring failure: if it reached SENT, record it as
        # sent (no resend). Only explicit 4xx responses are safe to retry;
        # transport and 5xx failures are ambiguous and must never auto-resend.
        found = _find_sent_by_message_id(current_user.id, message_id)
        if found:
            final = store.finish_execute(action_id, exec_status="sent", sent_message_id=found)
            assert final is not None
            return ExecuteActionResponse(item=_to_model(final), sent_message_id=found)
        exec_error = str(getattr(exc, "detail", exc))
        if isinstance(exc, HTTPException) and 400 <= exc.status_code < 500:
            store.finish_execute(action_id, exec_status="failed", exec_error=exec_error)
            raise
        store.finish_execute(action_id, exec_status="unknown", exec_error=exec_error)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Couldn't confirm whether the reply was sent. Check your Sent folder before retrying.",
        ) from exc

    final = store.finish_execute(action_id, exec_status="sent", sent_message_id=response.id)
    assert final is not None
    return ExecuteActionResponse(item=_to_model(final), sent_message_id=response.id)


@router.get("/gmail-insight/{thread_id}", response_model=GmailInsightResponse)
def gmail_insight(
    thread_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> GmailInsightResponse:
    """AI summary + suggested next step for a Gmail thread — powers the bar in
    the Gmail reader panel. Cached per (user, thread) until the message count
    changes."""
    try:
        raw = _run_panel_gws(
            current_user.id,
            ["gmail", "users", "threads", "get", "--params",
             json.dumps({"userId": "me", "id": thread_id, "format": "full"})],
        )
        detail = _thread_detail(current_user.id, raw)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to load the Gmail thread for insight.",
        ) from exc
    key = (current_user.id, thread_id)
    with _insight_cache_lock:
        cached = _INSIGHT_CACHE.get(key)
    if cached is not None and cached[0] == len(detail.messages):
        return cached[1]
    excerpt = "\n\n".join(
        f"{m.sender}: {(m.body or m.snippet or '')[:600]}" for m in detail.messages[-8:]
    )
    try:
        usage(current_user.id, charge=True)
        insight = summarize_thread(subject=detail.subject, thread_excerpt=excerpt)
    except ActionClassifierUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="No language model is configured.") from exc
    response = GmailInsightResponse(summary=insight.summary, suggestion=insight.suggestion)
    with _insight_cache_lock:
        if get_user_identity(current_user.id) is not None:
            if key not in _INSIGHT_CACHE and len(_INSIGHT_CACHE) >= _INSIGHT_CACHE_MAX:
                _INSIGHT_CACHE.clear()
            _INSIGHT_CACHE[key] = (len(detail.messages), response)
    return response


@router.get("/for-thread/{thread_id}", response_model=ThreadActionsResponse)
def actions_for_thread(
    thread_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> ThreadActionsResponse:
    """Action item(s) for a Gmail thread — backs the Gmail reader's action bar,
    sharing the same rows as the Actions tab. If the thread has no item yet
    (e.g. older than the scan window), one is derived on the fly so the bar
    always has options."""
    items = store.list_items_for_thread(current_user.id, DEFAULT_SOURCE, thread_id)
    if not items:
        derive_thread_actions(current_user.id, current_user.email, thread_id)
        items = store.list_items_for_thread(current_user.id, DEFAULT_SOURCE, thread_id)
    return ThreadActionsResponse(items=[_to_model(i) for i in items])
