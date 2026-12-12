from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from backend.api.session_locks import get_session_lock as _get_session_lock
from backend.chat_engine import compute_tool_grounded, handle_chat_turn
from backend.observability.grounding import emit_grounding_telemetry
from backend.observability.langsmith_helpers import redact_for_trace, turn_span
from backend.config.config import get_settings as _get_settings_for_planner
from backend.persistence.db import append_message, create_chat_session, create_confirmation, create_tool_call, delete_chat_session, get_chat_session, get_pending_confirmation, list_chat_sessions, list_messages, list_tool_calls, update_chat_session_title
from backend.dependencies import CurrentUser, get_current_user
from backend.models.schemas import ChatSessionSummary, ConfirmationRecord, CreateSessionRequest, PostMessageRequest, PostMessageResponse, SessionDetailResponse, StoredMessage, ToolCallRecord, UpdateSessionRequest
from backend.services.usage import usage
from backend.services.uploads_store import MAX_BATCH_BYTES, MAX_BATCH_FILES, authoritative_batch_size


router = APIRouter(prefix="/sessions", tags=["sessions"])

def _derive_session_title(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    cleaned = re.sub(r"[?.!]+$", "", cleaned)
    if not cleaned:
        return "Conversation"

    cleaned = cleaned[0].upper() + cleaned[1:]
    if len(cleaned) <= 52:
        return cleaned

    shortened = cleaned[:52].rstrip()
    if " " in shortened:
        shortened = shortened.rsplit(" ", 1)[0]
    return shortened.rstrip(" ,;:-") + "..."


def _serialize_session(row) -> ChatSessionSummary:
    return ChatSessionSummary(
        id=str(row["id"]),
        title=row["title"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _serialize_message(row) -> StoredMessage:
    metadata_value: str | None = None
    try:
        raw_metadata = row["metadata_json"]
    except (IndexError, KeyError):
        raw_metadata = None
    if raw_metadata is not None:
        metadata_value = str(raw_metadata)
    return StoredMessage(
        id=str(row["id"]),
        role=str(row["role"]),
        content=str(row["content"]),
        view_context_json=row["view_context_json"],
        metadata_json=metadata_value,
        ts=str(row["ts"]),
    )


def _serialize_tool_call(row) -> ToolCallRecord:
    metadata_value = None
    if "metadata_json" in row.keys() and row["metadata_json"]:
        try:
            metadata_value = json.loads(str(row["metadata_json"]))
        except json.JSONDecodeError:
            metadata_value = None
    return ToolCallRecord(
        id=str(row["id"]),
        message_id=str(row["message_id"]),
        tool=str(row["tool"]),
        argv=json.loads(str(row["argv_json"])),
        result_json=json.loads(str(row["result_json"])) if row["result_json"] else None,
        exit_code=int(row["exit_code"]),
        duration_ms=int(row["duration_ms"]),
        metadata=metadata_value,
        ts=str(row["ts"]),
    )


def _serialize_confirmation(row) -> ConfirmationRecord:
    return ConfirmationRecord(
        id=str(row["id"]),
        session_id=str(row["chat_session_id"]),
        argv=json.loads(str(row["argv_json"])),
        preview=json.loads(str(row["preview_json"])),
        risk_class=str(row["risk_class"]),
        status=str(row["status"]),
        edited_argv=json.loads(str(row["edited_argv_json"])) if row["edited_argv_json"] else None,
        created_at=str(row["created_at"]),
        resolved_at=str(row["resolved_at"]) if row["resolved_at"] else None,
    )


@router.get("", response_model=list[ChatSessionSummary])
def get_sessions(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: CurrentUser = Depends(get_current_user),
) -> list[ChatSessionSummary]:
    rows = list_chat_sessions(current_user.id, limit=limit, offset=offset)
    return [_serialize_session(row) for row in rows]


@router.post("", response_model=ChatSessionSummary, status_code=status.HTTP_201_CREATED)
def post_session(
    payload: CreateSessionRequest | None = None,
    current_user: CurrentUser = Depends(get_current_user),
) -> ChatSessionSummary:
    row = create_chat_session(current_user.id, title=payload.title if payload else None)
    return _serialize_session(row)


@router.patch("/{session_id}", response_model=ChatSessionSummary)
def patch_session(
    session_id: str,
    payload: UpdateSessionRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> ChatSessionSummary:
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Session title cannot be empty")

    row = update_chat_session_title(current_user.id, session_id, title)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return _serialize_session(row)


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_session(
    session_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    with _get_session_lock(session_id):
        deleted = delete_chat_session(current_user.id, session_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{session_id}", response_model=SessionDetailResponse)
def get_session_detail(
    session_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> SessionDetailResponse:
    row = get_chat_session(current_user.id, session_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    messages = list_messages(session_id)
    pending_confirmation = get_pending_confirmation(current_user.id, session_id)
    return SessionDetailResponse(
        session=_serialize_session(row),
        messages=[_serialize_message(message_row) for message_row in messages],
        tool_calls=[_serialize_tool_call(tool_call_row) for tool_call_row in list_tool_calls(session_id)],
        pending_confirmation=_serialize_confirmation(pending_confirmation) if pending_confirmation else None,
    )


@router.post("/{session_id}/messages", response_model=PostMessageResponse)
def post_message(
    session_id: str,
    payload: PostMessageRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> PostMessageResponse:
    with _get_session_lock(session_id):
        return _post_message_locked(session_id, payload, current_user)


def _enforce_batch_attachment_quota(user_id: str, payload: PostMessageRequest) -> None:
    """Cap the files attached to a single message ("at once").

    Sizes come from the store, never the client, so the cap can't be spoofed.
    """
    attachments = payload.view_context.attachments if payload.view_context else None
    if not attachments:
        return
    upload_ids = [item.upload_id for item in attachments if item.upload_id]
    count, total = authoritative_batch_size(user_id, upload_ids)
    if count > MAX_BATCH_FILES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"You can attach at most {MAX_BATCH_FILES} files to a single message.",
        )
    if total > MAX_BATCH_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Attachments on a single message can total at most {MAX_BATCH_BYTES // (1024 * 1024)} MB.",
        )


def _post_message_locked(
    session_id: str,
    payload: PostMessageRequest,
    current_user: CurrentUser,
) -> PostMessageResponse:
    row = get_chat_session(current_user.id, session_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    _enforce_batch_attachment_quota(current_user.id, payload)
    usage(current_user.id, charge=True)

    # Phase 7 M2.4 (PHASE-07.24): outer per-session RLock wraps the whole
    # turn critical section so concurrent POSTs to the same session
    # serialize, including the initial session lookup. Acquire BEFORE
    # persisting the user message so the second request sees the first's
    # full transcript when it loads history. The turn_span sits inside this
    # lock; planner spans (when CHAT_PLANNER_MODE=on) nest under it via
    # langsmith contextvar tracking.
    settings = _get_settings_for_planner()
    planner_mode = settings.chat_planner_mode.lower()
    span_tags = ["planner" if planner_mode == "on" else "simple_loop"]

    with turn_span(
        session_id=session_id,
        user_id=current_user.id,
        tags=span_tags,
    ) as _span:
        view_context_json = payload.view_context.model_dump_json(exclude_none=True) if payload.view_context else None
        pending_clarify = None
        if planner_mode == "on":
            from backend.persistence.planner_runs import list_pending_runs
            pending_clarify = next(
                (
                    run for run in list_pending_runs(session_id)
                    if run["pending_kind"] == "clarify"
                    and run["user_id"] == current_user.id
                    and run["pending_clarification_id"]
                ),
                None,
            )

        routed_as_clarification_answer = False
        if pending_clarify is not None:
            from fastapi import HTTPException as _FastAPIHTTPException

            from backend.api.clarifications import (
                ClarificationAnswer,
                _validate_clarification_answer,
            )

            answer_payload = ClarificationAnswer(
                selected_option_ids=[],
                free_text=payload.text,
            )
            try:
                _validate_clarification_answer(pending_clarify, answer_payload)
            except _FastAPIHTTPException:
                # The main chat box is allowed to supersede a clarification,
                # but it must not bypass option/danger validation. If the
                # text cannot be a valid answer, treat it as a fresh user
                # turn; process_turn will abandon the stale clarification.
                pending_clarify = None
            else:
                from backend.agents.planner import resume_with_clarification_answer

                user_message = append_message(
                    chat_session_id=session_id,
                    role="user",
                    content=payload.text,
                    view_context_json=view_context_json,
                    metadata_json=json.dumps({
                        "_clarification_answer_for": pending_clarify["pending_clarification_id"],
                        "selected_option_ids": [],
                        "free_text": payload.text,
                    }, ensure_ascii=False),
                )
                turn_result = resume_with_clarification_answer(
                    planner_run_id=pending_clarify["id"],
                    answer={
                        "clarification_id": pending_clarify["pending_clarification_id"],
                        "selected_option_ids": [],
                        "free_text": payload.text,
                    },
                )
                routed_as_clarification_answer = True
                _span.metadata["routed_as_clarification_answer"] = True

        if not routed_as_clarification_answer:
            user_message = append_message(
                chat_session_id=session_id,
                role="user",
                content=payload.text,
                view_context_json=view_context_json,
            )
            conversation_history = list_messages(session_id)

            current_title = str(row["title"] or "").strip()
            if (not current_title or current_title.lower() == "new conversation") and sum(
                1 for message_row in conversation_history if str(message_row["role"]) == "user"
            ) == 1:
                updated_row = update_chat_session_title(current_user.id, session_id, _derive_session_title(payload.text))
                if updated_row is not None:
                    row = updated_row

            if planner_mode == "on":
                # Lazy import — planner module reaches into the LangGraph
                # SqliteSaver, which is set up at app lifespan start. Avoids
                # import-cycle risk and keeps the simple-loop path
                # zero-dependency on agents/.
                from backend.agents.planner import process_turn
                turn_result = process_turn(
                    user_id=current_user.id,
                    user_email=current_user.email,
                    granted_scopes=list(current_user.scopes),
                    session_id=session_id,
                    user_message_id=user_message["id"],
                    prompt=payload.text,
                    conversation_history=[dict(m) for m in conversation_history],
                )
            else:
                turn_result = handle_chat_turn(
                    user_id=current_user.id,
                    user_email=current_user.email,
                    granted_scopes=current_user.scopes,
                    user_message=payload.text,
                    conversation_history=conversation_history,
                )
        # R1 (verification-intent gate) reads metadata.tool_grounded on the
        # PRIOR assistant turn to decide whether a subsequent "recheck"-style
        # message must re-execute a tool. Computing it here — the public-API
        # boundary — guarantees every turn (simple-loop or planner) is
        # tagged, without touching the 50+ TurnResult construction sites.
        assistant_metadata = dict(turn_result.metadata) if turn_result.metadata else {}
        assistant_metadata["tool_grounded"] = compute_tool_grounded(turn_result.tool_calls)
        turn_result.metadata = assistant_metadata
        assistant_metadata_json = json.dumps(assistant_metadata, ensure_ascii=False)
        assistant_message = append_message(
            chat_session_id=session_id,
            role="assistant",
            content=turn_result.assistant_content,
            metadata_json=assistant_metadata_json,
        )

        # R6: per-turn numeric grounding telemetry (never blocks chat).
        # Emits numeric_grounding.turn_summary for every turn, and numeric_grounding.alert
        # when ungrounded numbers appear in prose with no structured blocks rendered.
        emit_grounding_telemetry(
            session_id=session_id,
            assistant_content=turn_result.assistant_content,
            tool_calls=turn_result.tool_calls,
            structured_blocks=assistant_metadata.get("structured_blocks"),
        )
        pending_confirmation = None

        # Phase 7 fix (Codex #1): planner-originated confirmations are
        # already persisted by execute_step's idempotent helper. Surface
        # the existing row to the UI so the confirmation drawer opens
        # without a manual refetch. The _planner_pending_confirmation_id
        # metadata flag distinguishes from simple-loop confirmations.
        planner_pending_id = (turn_result.metadata or {}).get("_planner_pending_confirmation_id")
        if planner_pending_id:
            from backend.persistence.db import get_confirmation as _get_confirmation
            existing_row = _get_confirmation(current_user.id, str(planner_pending_id))
            if existing_row is not None:
                pending_confirmation = _serialize_confirmation(existing_row)
        elif turn_result.pending_confirmation is not None:
            pending_confirmation_row = create_confirmation(
                chat_session_id=session_id,
                user_id=current_user.id,
                argv=list(turn_result.pending_confirmation["argv"]),
                preview=dict(turn_result.pending_confirmation["preview"]),
                risk_class=str(turn_result.pending_confirmation["risk_class"]),
            )
            pending_confirmation = _serialize_confirmation(pending_confirmation_row)

        persisted_tool_calls: list[ToolCallRecord] = []
        for tool_call in turn_result.tool_calls:
            # PR-2 #7: pass the in-memory ToolExecution.id so the persisted
            # row's id matches the value the LLM (and later present_table's
            # validator) saw at dispatch time.
            tool_call_row = create_tool_call(
                message_id=assistant_message["id"],
                tool=tool_call.tool,
                argv=tool_call.argv,
                result_json=tool_call.result_json,
                exit_code=tool_call.exit_code,
                duration_ms=tool_call.duration_ms,
                metadata=tool_call.metadata,
                id=tool_call.id,
            )
            persisted_tool_calls.append(_serialize_tool_call(tool_call_row))

        session_row = get_chat_session(current_user.id, session_id)
        if session_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

        # Attach minimal structural metadata to the span (no user content).
        _span.metadata["had_pending_confirmation"] = pending_confirmation is not None
        _span.metadata["tool_call_count"] = len(persisted_tool_calls)
        # Bounded assistant preview for trace UX; redact_for_trace still
        # enforces the hard secret blocklist/content policy.
        preview_text = turn_result.assistant_content or ""
        _span.metadata["assistant_preview"] = redact_for_trace(preview_text[:800])

        return PostMessageResponse(
            session=_serialize_session(session_row),
            user_message=_serialize_message(user_message),
            assistant_message=_serialize_message(assistant_message),
            tool_calls=persisted_tool_calls,
            pending_confirmation=pending_confirmation,
        )
