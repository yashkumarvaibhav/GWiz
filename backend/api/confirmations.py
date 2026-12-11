from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.chat_engine import (
    RECIPIENT_PREVIEW_KINDS,
    build_confirmation_argv,
    confirmation_cancel_message,
    confirmation_resolution_message,
    execute_confirmed_mutation,
    validate_confirmation_argv_recipients,
    validate_recipient_email_addresses,
)
from backend.dependencies import CurrentUser, get_current_user
from backend.api.sessions import _serialize_confirmation, _serialize_message, _serialize_session, _serialize_tool_call
from backend.models.schemas import ConfirmationRecord, EditConfirmationRequest, ResolveConfirmationResponse, ToolCallRecord
from backend.persistence.db import append_message, claim_pending_confirmation, create_execution, create_tool_call, get_chat_session, get_confirmation, update_confirmation


def _build_action_receipt(preview: dict, original_preview: dict, was_edited: bool) -> str:
    """Bug-2 follow-up: render an 'action receipt' markdown that shows what
    was actually sent (and the draft, if the user edited before approving).
    Persisted as an extra assistant message so the chat transcript records
    the action details (recipient, subject, body) instead of just 'I sent
    the email'.
    """
    kind = str(preview.get("kind") or "")

    def _fmt_gmail(p: dict) -> list[str]:
        lines: list[str] = []
        to = p.get("to") or p.get("recipient") or ""
        if isinstance(to, list):
            to = ", ".join(str(t) for t in to)
        subject = p.get("subject") or ""
        body = (p.get("body") or p.get("body_preview") or "").strip()
        if to:
            lines.append(f"- **To:** {to}")
        if subject:
            lines.append(f"- **Subject:** {subject}")
        if body:
            # Render body as a blockquote for readability
            quoted = "\n".join(f"  > {line}" for line in body.splitlines() or [body])
            lines.append(f"- **Body:**\n{quoted}")
        return lines

    def _fmt_calendar(p: dict) -> list[str]:
        lines: list[str] = []
        if title := p.get("title") or p.get("subject"):
            lines.append(f"- **Title:** {title}")
        if when := p.get("when_label") or p.get("start"):
            lines.append(f"- **When:** {when}")
        if attendees := p.get("to") or p.get("attendees"):
            if isinstance(attendees, list):
                attendees = ", ".join(str(a) for a in attendees)
            lines.append(f"- **Attendees:** {attendees}")
        return lines

    if kind in ("gmail.send", "gmail.draft"):
        action_label = "Sent email" if kind == "gmail.send" else "Drafted email"
        formatter = _fmt_gmail
    elif kind in ("calendar.event_invite", "calendar.event_update", "calendar.event_cancel"):
        action_label = {
            "calendar.event_invite": "Sent calendar invite",
            "calendar.event_update": "Updated calendar event",
            "calendar.event_cancel": "Cancelled calendar event",
        }[kind]
        formatter = _fmt_calendar
    else:
        # Unknown kind — fall back to a generic dump of the preview minus kind
        action_label = "Executed action"
        def formatter(p: dict[str, Any]) -> list[str]:
            return [f"- **{k}:** {v}" for k, v in p.items() if k != "kind"]

    sent_lines = formatter(preview)
    sections = [f"**{action_label}:**", *sent_lines] if sent_lines else [f"**{action_label}.**"]

    if was_edited:
        draft_lines = formatter(original_preview)
        if draft_lines:
            sections = [
                f"**{action_label}** *(edited from draft)*",
                "",
                "**You sent:**",
                *sent_lines,
                "",
                "**Originally suggested:**",
                *draft_lines,
            ]
    return "\n".join(sections)


router = APIRouter(prefix="/confirmations", tags=["confirmations"])


def _planner_run_id_for(confirmation_row) -> str | None:
    """Phase 7 M4.2: if a confirmation was created by a planner step,
    its metadata_json carries planner_run_id. Returns None for non-planner
    (existing simple-loop) confirmations."""
    raw = confirmation_row["metadata_json"]
    if not raw:
        return None
    try:
        md = json.loads(str(raw))
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(md, dict):
        return None
    return md.get("planner_run_id")


def _pending_confirmation_for_response(
    current_user: CurrentUser,
    pending_confirmation_id: str | None,
) -> ConfirmationRecord | None:
    if not pending_confirmation_id:
        return None
    row = get_confirmation(current_user.id, pending_confirmation_id)
    if row is None or str(row["status"]) != "pending":
        return None
    return _serialize_confirmation(row)


def _finalize_confirmation_messages(
    *,
    session_id: str,
    confirmation_row,
    execution,
    executed_argv: list[str],
    decision: str,
    original_argv: list[str],
    preview: dict,
    is_planner: bool,
) -> tuple[Any, list[ToolCallRecord], list, str | None]:
    """Phase 7 Codex #8 fix: write the right message(s) per confirmation kind.

    Non-planner (simple loop): keep existing behavior — one assistant
    message with the canned 'I sent the email' resolution text, tool_call
    linked to it. Return that message.

    Planner-originated: SKIP the resolution message (would duplicate the
    planner's synthesis), call _maybe_resume_planner to produce the
    follow-up message, link the tool_call to THAT message, return it.
    Falls back to creating a minimal placeholder if the resume produces
    no message (e.g., legacy run state).
    """
    execution_payload = {
        "exit_code": execution.exit_code,
        "result_summary": execution.result_json or {},
        "tool_call_id": "",  # filled in after we create the row
        "duration_ms": execution.duration_ms,
    }

    # Helper deferred until AFTER the primary assistant message is written
    # so the chat timeline reads: synthesis/resolution → receipt.
    def _append_receipt_if_applicable() -> list:
        if execution.exit_code != 0:
            return []
        original_preview = json.loads(str(confirmation_row["preview_json"]))
        was_edited = decision == "edited_and_approved"
        receipt_content = _build_action_receipt(preview, original_preview, was_edited)
        if not receipt_content:
            return []
        return [append_message(
            chat_session_id=session_id,
            role="assistant",
            content=receipt_content,
            metadata_json=json.dumps({
                "_action_receipt_for_confirmation": str(confirmation_row["id"]),
                "_action_receipt_decision": decision,
            }, ensure_ascii=False),
        )]

    if not is_planner:
        # Existing simple-loop flow, unchanged from M4.1 era.
        assistant_message = append_message(
            chat_session_id=session_id,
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
            id=execution.id,
        )
        receipt_messages = _append_receipt_if_applicable()
        return assistant_message, [_serialize_tool_call(tool_call_row)], receipt_messages, None

    # Planner-originated path: produce the synthesized continuation first,
    # then link the tool_call to that follow-up message. No duplicate
    # "I sent the email" — synthesize covers it.
    extra_messages, extra_tool_calls, pending_confirmation_id = _maybe_resume_planner(
        confirmation_row=confirmation_row,
        decision=decision,
        original_argv=original_argv,
        executed_argv=executed_argv,
        preview=preview,
        execution_payload=execution_payload,
        session_id=session_id,
    )
    if extra_messages:
        target_message = extra_messages[0]
    else:
        # Resume produced no follow-up (planner_run abandoned / wrong
        # status / etc). Fall back to the resolution message so the
        # tool_call still has a parent.
        target_message = append_message(
            chat_session_id=session_id,
            role="assistant",
            content=confirmation_resolution_message(preview, execution),
        )

    tool_call_row = create_tool_call(
        message_id=target_message["id"],
        tool=execution.tool,
        argv=execution.argv,
        result_json=execution.result_json,
        exit_code=execution.exit_code,
        duration_ms=execution.duration_ms,
        metadata=execution.metadata,
        id=execution.id,
    )

    receipt_messages = _append_receipt_if_applicable()
    return (
        target_message,
        [_serialize_tool_call(tool_call_row), *extra_tool_calls],
        receipt_messages,
        pending_confirmation_id,
    )


def _maybe_resume_planner(
    *,
    confirmation_row,
    decision: str,
    original_argv: list[str],
    executed_argv: list[str] | None,
    preview: dict,
    execution_payload: dict[str, Any] | None,
    session_id: str,
) -> tuple[list, list[ToolCallRecord], str | None]:
    """If the confirmation was planner-originated, resume the graph.

    Returns (extra_assistant_messages, extra_tool_calls, pending_confirmation_id)
    to append/surface after the confirmation decision.
    """
    planner_run_id = _planner_run_id_for(confirmation_row)
    if planner_run_id is None:
        return [], [], None

    # Lazy import — planner module owns the SqliteSaver lifecycle.
    from backend.agents.planner import resume_with_confirmation_decision

    try:
        turn_result = resume_with_confirmation_decision(
            planner_run_id=planner_run_id,
            confirmation_id=str(confirmation_row["id"]),
            decision=decision,
            original_argv=original_argv,
            executed_argv=executed_argv,
            preview=preview,
            execution=execution_payload,
        )
    except (LookupError, RuntimeError) as exc:
        # Run was already resolved / abandoned / wrong state. Don't fail
        # the confirmation flow; just skip the continuation.
        from backend.agents.planner import logger as planner_logger
        planner_logger.warning(
            "could not resume planner_run %s after confirmation decision: %s",
            planner_run_id, exc,
        )
        return [], [], None

    metadata_json = (
        json.dumps(turn_result.metadata, ensure_ascii=False)
        if turn_result.metadata
        else None
    )
    follow_up = append_message(
        chat_session_id=session_id,
        role="assistant",
        content=turn_result.assistant_content or "Continuing...",
        metadata_json=metadata_json,
    )
    extra_tool_calls: list[ToolCallRecord] = []
    for tool_call in turn_result.tool_calls:
        tool_call_row = create_tool_call(
            message_id=follow_up["id"],
            tool=tool_call.tool,
            argv=tool_call.argv,
            result_json=tool_call.result_json,
            exit_code=tool_call.exit_code,
            duration_ms=tool_call.duration_ms,
            metadata=tool_call.metadata,
            id=tool_call.id,
        )
        extra_tool_calls.append(_serialize_tool_call(tool_call_row))
    pending_confirmation_id = None
    planner_pending_id = (turn_result.metadata or {}).get("_planner_pending_confirmation_id")
    if planner_pending_id:
        pending_confirmation_id = str(planner_pending_id)
    return [follow_up], extra_tool_calls, pending_confirmation_id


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
        validate_recipient_email_addresses(payload.to, label="Edited recipients")
        merged["to"] = payload.to
        # A manual edit is explicit user authorization (user_supplied provenance). Record the
        # edited recipients as grounded so the send guard accepts them (recipient-provenance R-C).
        existing = merged.get("grounded_recipients")
        grounded = list(existing) if isinstance(existing, list) else []
        grounded.extend(payload.to)
        deduped_grounded: list[str] = []
        seen: set[str] = set()
        for email in grounded:
            key = str(email).strip().lower()
            if key and key not in seen:
                seen.add(key)
                deduped_grounded.append(str(email))
        merged["grounded_recipients"] = deduped_grounded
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
    # Phase 7 Codex #2: claim the row atomically BEFORE executing the
    # mutation. If another concurrent request already won the race,
    # bail out with 409 — only the winner executes the side effect.
    if not claim_pending_confirmation(confirmation_id, intermediate_status="approving"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Confirmation is no longer pending (already approved, edited, or cancelled).",
        )
    preview = json.loads(str(confirmation_row["preview_json"]))
    kind = str(preview.get("kind") or "")
    if kind in RECIPIENT_PREVIEW_KINDS:
        try:
            argv = build_confirmation_argv(preview, user_id=current_user.id)
        except ValueError as exc:
            update_confirmation(confirmation_id=confirmation_id, status="pending")
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    else:
        argv = json.loads(str(confirmation_row["argv_json"]))
        try:
            validate_confirmation_argv_recipients(argv, preview)
        except ValueError as exc:
            update_confirmation(confirmation_id=confirmation_id, status="pending")
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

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
    is_planner = _planner_run_id_for(confirmation_row) is not None

    assistant_message, tool_calls, receipt_messages, pending_confirmation_id = _finalize_confirmation_messages(
        session_id=str(session_row["id"]),
        confirmation_row=confirmation_row,
        execution=execution,
        executed_argv=execution.argv,
        decision="approved",
        original_argv=argv,
        preview=preview,
        is_planner=is_planner,
    )

    refreshed_session = _resolve_session(current_user, confirmation_row)
    pending_confirmation = _pending_confirmation_for_response(current_user, pending_confirmation_id)
    return ResolveConfirmationResponse(
        session=_serialize_session(refreshed_session),
        assistant_message=_serialize_message(assistant_message),
        tool_calls=tool_calls,
        confirmation=_serialize_confirmation(updated_confirmation),
        pending_confirmation=pending_confirmation,
        additional_messages=[_serialize_message(m) for m in receipt_messages],
    )


@router.post("/{confirmation_id}/edit", response_model=ResolveConfirmationResponse)
def edit_confirmation(
    confirmation_id: str,
    payload: EditConfirmationRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> ResolveConfirmationResponse:
    confirmation_row = _require_pending_confirmation(current_user, confirmation_id)
    # Phase 7 Codex #2: same CAS guard as approve.
    if not claim_pending_confirmation(confirmation_id, intermediate_status="approving"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Confirmation is no longer pending (already approved, edited, or cancelled).",
        )
    try:
        preview = json.loads(str(confirmation_row["preview_json"]))
        merged_preview = _merged_preview(preview, payload)
        argv = build_confirmation_argv(merged_preview, user_id=current_user.id)
    except ValueError as exc:
        update_confirmation(confirmation_id=confirmation_id, status="pending")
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
    is_planner = _planner_run_id_for(confirmation_row) is not None
    original_argv = json.loads(str(confirmation_row["argv_json"]))

    assistant_message, tool_calls, receipt_messages, pending_confirmation_id = _finalize_confirmation_messages(
        session_id=str(session_row["id"]),
        confirmation_row=confirmation_row,
        execution=execution,
        executed_argv=execution.argv,
        decision="edited_and_approved",
        original_argv=original_argv,
        preview=merged_preview,
        is_planner=is_planner,
    )

    refreshed_session = _resolve_session(current_user, confirmation_row)
    pending_confirmation = _pending_confirmation_for_response(current_user, pending_confirmation_id)
    return ResolveConfirmationResponse(
        session=_serialize_session(refreshed_session),
        assistant_message=_serialize_message(assistant_message),
        tool_calls=tool_calls,
        confirmation=_serialize_confirmation(updated_confirmation),
        pending_confirmation=pending_confirmation,
        additional_messages=[_serialize_message(m) for m in receipt_messages],
    )


@router.post("/{confirmation_id}/cancel", response_model=ResolveConfirmationResponse)
def cancel_confirmation(
    confirmation_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> ResolveConfirmationResponse:
    confirmation_row = _require_pending_confirmation(current_user, confirmation_id)
    # Phase 7 Codex #2: cancel doesn't execute a mutation, but the CAS
    # still prevents the user from receiving a "denied" response when
    # another tab actually approved (and the approve already shipped).
    if not claim_pending_confirmation(confirmation_id, intermediate_status="denying"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Confirmation is no longer pending (already approved, edited, or cancelled).",
        )
    preview = json.loads(str(confirmation_row["preview_json"]))
    updated_confirmation = update_confirmation(confirmation_id=confirmation_id, status="denied")

    session_row = _resolve_session(current_user, confirmation_row)

    # Phase 7 M4.2: planner resume on cancel. The planner is told
    # decision='denied', execution is None — synthesize will explain
    # that the user declined this step.
    original_argv = json.loads(str(confirmation_row["argv_json"]))
    extra_messages, extra_tool_calls, pending_confirmation_id = _maybe_resume_planner(
        confirmation_row=confirmation_row,
        decision="denied",
        original_argv=original_argv,
        executed_argv=None,
        preview=preview,
        execution_payload=None,
        session_id=str(session_row["id"]),
    )
    if extra_messages:
        assistant_message = extra_messages[0]
        tool_calls = extra_tool_calls
    else:
        assistant_message = append_message(
            chat_session_id=str(session_row["id"]),
            role="assistant",
            content=confirmation_cancel_message(preview),
        )
        tool_calls = []

    refreshed_session = _resolve_session(current_user, confirmation_row)
    pending_confirmation = _pending_confirmation_for_response(current_user, pending_confirmation_id)
    return ResolveConfirmationResponse(
        session=_serialize_session(refreshed_session),
        assistant_message=_serialize_message(assistant_message),
        tool_calls=tool_calls,
        confirmation=_serialize_confirmation(updated_confirmation),
        pending_confirmation=pending_confirmation,
    )
