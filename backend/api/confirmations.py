from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, status

from backend.chat_engine import build_confirmation_argv, confirmation_cancel_message, confirmation_resolution_message, execute_confirmed_mutation
from backend.persistence.db import append_message, create_execution, create_tool_call, get_chat_session, get_confirmation, update_confirmation
from backend.dependencies import CurrentUser, get_current_user
from backend.api.sessions import _serialize_confirmation, _serialize_message, _serialize_session, _serialize_tool_call
from backend.models.schemas import EditConfirmationRequest, ResolveConfirmationResponse, ToolCallRecord


router = APIRouter(prefix="/confirmations", tags=["confirmations"])


def _require_pending_confirmation(current_user: CurrentUser, confirmation_id: str):
    row = get_confirmation(current_user.id, confirmation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Confirmation not found")
    if str(row["status"]) != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Confirmation is no longer pending")
    return row


def _resolve_session(current_user: CurrentUser, confirmation_row):
    session_row = get_chat_session(current_user.id, str(confirmation_row["chat_session_id"]))
    if session_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return session_row


def _merged_preview(preview: dict, payload: EditConfirmationRequest | None) -> dict:
    if payload is None:
        return preview

    merged = dict(preview)
    if payload.to is not None:
        merged["to"] = payload.to
    if payload.subject is not None:
        merged["subject"] = payload.subject
    if payload.body is not None:
        merged["body"] = payload.body
        merged["body_preview"] = payload.body
    return merged


@router.post("/{confirmation_id}/approve", response_model=ResolveConfirmationResponse)
def approve_confirmation(
    confirmation_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> ResolveConfirmationResponse:
    confirmation_row = _require_pending_confirmation(current_user, confirmation_id)
    preview = json.loads(str(confirmation_row["preview_json"]))
    kind = str(preview.get("kind") or "")
    if kind in {"gmail.draft", "gmail.send", "calendar.event_invite"}:
        try:
            argv = build_confirmation_argv(preview, user_id=current_user.id)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    else:
        argv = json.loads(str(confirmation_row["argv_json"]))

    execution = execute_confirmed_mutation(argv, current_user.id)
    create_execution(
        confirmation_id=confirmation_id,
        exit_code=execution.exit_code,
        stdout_json=execution.result_json,
        stderr=None if execution.exit_code == 0 else json.dumps(execution.result_json) if execution.result_json is not None else None,
        duration_ms=execution.duration_ms,
    )
    updated_confirmation = update_confirmation(confirmation_id=confirmation_id, status="approved")

    session_row = _resolve_session(current_user, confirmation_row)
    assistant_message = append_message(
        chat_session_id=str(session_row["id"]),
        role="assistant",
        content=confirmation_resolution_message(preview, execution),
    )
    tool_call_row = create_tool_call(
        message_id=assistant_message["id"],
        tool=execution.tool,
        argv=execution.argv,
        result_json=execution.result_json,
        exit_code=execution.exit_code,
        duration_ms=execution.duration_ms,
        metadata=execution.metadata,
    )
    tool_calls: list[ToolCallRecord] = [_serialize_tool_call(tool_call_row)]

    refreshed_session = _resolve_session(current_user, confirmation_row)
    return ResolveConfirmationResponse(
        session=_serialize_session(refreshed_session),
        assistant_message=_serialize_message(assistant_message),
        tool_calls=tool_calls,
        confirmation=_serialize_confirmation(updated_confirmation),
    )


@router.post("/{confirmation_id}/edit", response_model=ResolveConfirmationResponse)
def edit_confirmation(
    confirmation_id: str,
    payload: EditConfirmationRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> ResolveConfirmationResponse:
    confirmation_row = _require_pending_confirmation(current_user, confirmation_id)
    preview = json.loads(str(confirmation_row["preview_json"]))
    merged_preview = _merged_preview(preview, payload)
    try:
        argv = build_confirmation_argv(merged_preview, user_id=current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    execution = execute_confirmed_mutation(argv, current_user.id)
    create_execution(
        confirmation_id=confirmation_id,
        exit_code=execution.exit_code,
        stdout_json=execution.result_json,
        stderr=None if execution.exit_code == 0 else json.dumps(execution.result_json) if execution.result_json is not None else None,
        duration_ms=execution.duration_ms,
    )
    updated_confirmation = update_confirmation(confirmation_id=confirmation_id, status="approved", edited_argv=argv)

    session_row = _resolve_session(current_user, confirmation_row)
    assistant_message = append_message(
        chat_session_id=str(session_row["id"]),
        role="assistant",
        content=confirmation_resolution_message(merged_preview, execution),
    )
    tool_call_row = create_tool_call(
        message_id=assistant_message["id"],
        tool=execution.tool,
        argv=execution.argv,
        result_json=execution.result_json,
        exit_code=execution.exit_code,
        duration_ms=execution.duration_ms,
        metadata=execution.metadata,
    )
    tool_calls: list[ToolCallRecord] = [_serialize_tool_call(tool_call_row)]

    refreshed_session = _resolve_session(current_user, confirmation_row)
    return ResolveConfirmationResponse(
        session=_serialize_session(refreshed_session),
        assistant_message=_serialize_message(assistant_message),
        tool_calls=tool_calls,
        confirmation=_serialize_confirmation(updated_confirmation),
    )


@router.post("/{confirmation_id}/cancel", response_model=ResolveConfirmationResponse)
def cancel_confirmation(
    confirmation_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> ResolveConfirmationResponse:
    confirmation_row = _require_pending_confirmation(current_user, confirmation_id)
    preview = json.loads(str(confirmation_row["preview_json"]))
    updated_confirmation = update_confirmation(confirmation_id=confirmation_id, status="denied")

    session_row = _resolve_session(current_user, confirmation_row)
    assistant_message = append_message(
        chat_session_id=str(session_row["id"]),
        role="assistant",
        content=confirmation_cancel_message(preview),
    )

    refreshed_session = _resolve_session(current_user, confirmation_row)
    return ResolveConfirmationResponse(
        session=_serialize_session(refreshed_session),
        assistant_message=_serialize_message(assistant_message),
        tool_calls=[],
        confirmation=_serialize_confirmation(updated_confirmation),
    )
