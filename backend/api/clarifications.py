"""POST /sessions/{sid}/clarifications/{cid}/answer — resume a paused planner.

Phase 7 M4.1. PHASE_7_PLAN_V3 §E.

When the planner's clarify node interrupts, the frontend renders a card
the user can answer. The card POSTs here with the typed ClarificationAnswer.
This endpoint:
- Validates the user owns the session.
- Locates the corresponding planner_run in 'interrupted_clarify' state.
- Validates option IDs and kind-specific answer rules against the saved
  clarification payload.
- Resumes the graph via planner.resume_with_clarification_answer().
- Persists both the user's answer and the planner continuation, then returns
  a ClarificationResumeResponse that includes any pending confirmation
  produced while resuming the planner.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.api.session_locks import get_session_lock
from backend.api.sessions import (
    _serialize_confirmation,
    _serialize_message,
    _serialize_session,
    _serialize_tool_call,
)
from backend.services.usage import usage
from backend.chat_engine import TurnResult
from backend.dependencies import CurrentUser, get_current_user
from backend.models.schemas import ChatSessionSummary, ConfirmationRecord, StoredMessage, ToolCallRecord
from backend.persistence.db import (
    append_message,
    create_tool_call,
    get_confirmation,
    get_chat_session,
)


router = APIRouter(prefix="/sessions", tags=["clarifications"])


class ClarificationAnswer(BaseModel):
    """Typed payload posted by the frontend's <ClarificationCard>."""
    selected_option_ids: list[str] = Field(default_factory=list)
    free_text: str | None = None


def _validate_clarification_answer(planner_run: dict, payload: ClarificationAnswer) -> None:
    """Codex #7: enforce the option-ID allowlist + kind-specific rules.

    Reads the pending_clarification block we stashed into
    planner_runs.metadata_json when the clarify node interrupted.
    Raises HTTPException(400) on answer validation failure and 409 when a
    non-legacy pending run has unusable clarification metadata.

    If metadata is truly missing (legacy runs from before this fix), we fall
    back to permissive behavior. Present-but-invalid metadata fails closed.
    """
    raw_meta = planner_run.get("metadata_json")
    if not raw_meta:
        return
    try:
        meta = json.loads(str(raw_meta))
    except (json.JSONDecodeError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pending clarification metadata is invalid; please retry the request.",
        ) from exc
    if not isinstance(meta, dict):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pending clarification metadata is invalid; please retry the request.",
        )
    pending = (meta or {}).get("pending_clarification")
    if not isinstance(pending, dict):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pending clarification metadata is missing; please retry the request.",
        )
    kind = str(pending.get("kind") or "")
    if kind not in {"single_choice", "multi_choice", "free_text", "confirm_danger"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pending clarification metadata has an unknown kind; please retry the request.",
        )

    if "option_ids" not in pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pending clarification metadata has invalid option IDs; please retry the request.",
        )
    raw_option_ids = pending["option_ids"]
    if not isinstance(raw_option_ids, list):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pending clarification metadata has invalid option IDs; please retry the request.",
        )
    if any(not isinstance(option_id, str) or not option_id for option_id in raw_option_ids):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pending clarification metadata has invalid option IDs; please retry the request.",
        )
    allowlist = set(raw_option_ids)

    if "free_text_allowed" not in pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pending clarification metadata is invalid; please retry the request.",
        )
    raw_free_text_allowed = pending["free_text_allowed"]
    if not isinstance(raw_free_text_allowed, bool):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pending clarification metadata is invalid; please retry the request.",
        )
    free_text_allowed = raw_free_text_allowed

    submitted_ids = set(payload.selected_option_ids or [])
    free_text = (payload.free_text or "").strip()

    # Reject forged option IDs (the load-bearing safety check)
    if submitted_ids and not allowlist:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This clarification does not accept option selections.",
        )
    if submitted_ids and not submitted_ids.issubset(allowlist):
        forged = submitted_ids - allowlist
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Submitted option IDs not in allowlist: {sorted(forged)}",
        )

    # Kind-specific shape rules
    if kind == "single_choice":
        if submitted_ids and free_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="single_choice accepts either one selected_option_id or free_text, not both.",
            )
        if submitted_ids:
            if len(submitted_ids) != 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="single_choice requires exactly one selected_option_id.",
                )
        elif not (free_text_allowed and free_text):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="single_choice requires a selection or (if free_text_allowed) a free_text answer.",
            )
    elif kind == "multi_choice":
        validation = pending.get("validation") or {}
        if not isinstance(validation, dict):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Pending clarification metadata is invalid; please retry the request.",
            )
        try:
            min_sel = int(validation.get("min_selections", 1))
            max_sel = validation.get("max_selections")
            max_sel_int = int(max_sel) if max_sel is not None else None
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Pending clarification metadata is invalid; please retry the request.",
            ) from None
        if min_sel < 0 or (max_sel_int is not None and max_sel_int < min_sel):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Pending clarification metadata is invalid; please retry the request.",
            )
        if len(submitted_ids) < min_sel:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"multi_choice requires at least {min_sel} selection(s); got {len(submitted_ids)}.",
            )
        if max_sel_int is not None and len(submitted_ids) > max_sel_int:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"multi_choice allows at most {max_sel_int} selection(s); got {len(submitted_ids)}.",
            )
    elif kind == "free_text":
        if not free_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="free_text clarifications require a non-empty free_text answer.",
            )
    elif kind == "confirm_danger":
        # Must explicitly select the 'confirm' option ID — no inferred consent
        if "confirm" not in submitted_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="confirm_danger requires explicit selection of the 'confirm' option.",
            )


def _pending_clarification_metadata(planner_run: dict) -> dict[str, Any]:
    raw_meta = planner_run.get("metadata_json")
    if not raw_meta:
        return {}
    try:
        meta = json.loads(str(raw_meta))
    except (json.JSONDecodeError, TypeError):
        return {}
    pending = (meta or {}).get("pending_clarification")
    return pending if isinstance(pending, dict) else {}


class ClarificationResumeResponse(BaseModel):
    """Response shape after a clarification answer resumes the planner.

    Now (Bug 2 fix) returns the user's answer as a real user_message in
    addition to the planner's continuation assistant_message — so the
    frontend can append both to the transcript and the conversation
    history shows what the user actually picked.
    """
    session: ChatSessionSummary
    user_message: StoredMessage
    assistant_message: StoredMessage
    tool_calls: list[ToolCallRecord]
    pending_confirmation: ConfirmationRecord | None = None


def _format_answer_for_transcript(
    answer: ClarificationAnswer,
    planner_run: dict | None = None,
) -> str:
    """Turn the typed answer payload into a short text line suitable for
    a user message in the chat transcript."""
    parts: list[str] = []
    if answer.selected_option_ids:
        option_labels: dict[str, str] = {}
        if planner_run is not None:
            pending = _pending_clarification_metadata(planner_run)
            for option in pending.get("options") or []:
                if not isinstance(option, dict):
                    continue
                option_id = str(option.get("id") or "")
                label = str(option.get("label") or option_id)
                secondary = str(option.get("secondary") or "")
                rendered = label
                if secondary and secondary not in rendered:
                    rendered = f"{rendered} ({secondary})"
                if option_id:
                    option_labels[option_id] = rendered
        parts.append(", ".join(option_labels.get(str(s), str(s)) for s in answer.selected_option_ids))
    free_text = (answer.free_text or "").strip()
    if free_text:
        parts.append(free_text)
    return " — ".join(parts) if parts else "(no answer)"


@router.post(
    "/{session_id}/clarifications/{clarification_id}/answer",
    response_model=ClarificationResumeResponse,
)
def submit_clarification_answer(
    session_id: str,
    clarification_id: str,
    payload: ClarificationAnswer,
    current_user: CurrentUser = Depends(get_current_user),
) -> ClarificationResumeResponse:
    with get_session_lock(session_id):
        return _submit_clarification_answer_locked(
            session_id=session_id,
            clarification_id=clarification_id,
            payload=payload,
            current_user=current_user,
        )


def _submit_clarification_answer_locked(
    *,
    session_id: str,
    clarification_id: str,
    payload: ClarificationAnswer,
    current_user: CurrentUser,
) -> ClarificationResumeResponse:
    # Lazy import — planner module owns the SqliteSaver lifecycle.
    from backend.agents.planner import resume_with_clarification_answer

    # 1. The session must exist and belong to the caller.
    session_row = get_chat_session(current_user.id, session_id)
    if session_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    # 2. Find the active planner_run with this clarification_id pending.
    #    Brute-force scan since clarification_ids are not indexed; lists
    #    are tiny (one or two pending per session). M4 ships this; M5+
    #    can add an index if it ever matters.
    from backend.persistence.planner_runs import list_pending_runs

    candidates = list_pending_runs(session_id)
    target = next(
        (
            run for run in candidates
            if run["pending_kind"] == "clarify"
            and run["pending_clarification_id"] == clarification_id
            and run["user_id"] == current_user.id
        ),
        None,
    )
    if target is None:
        # Either wrong session, wrong user, abandoned, or stale.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No matching pending clarification — it may have been abandoned or already answered.",
        )

    # Codex #7: validate the answer against the server-side allowlist that
    # was stashed in planner_runs.metadata when the clarify node interrupted.
    # The endpoint must NOT trust client-supplied option_ids — if a
    # malicious user posts forged ids, we reject with 400.
    _validate_clarification_answer(target, payload)
    usage(current_user.id, charge=True)

    # Bug 2 fix: persist the user's answer as a user message in the
    # transcript BEFORE resuming the planner. Earlier code skipped
    # persistence ("answer is a sub-event of the original turn"), so
    # the ClarificationCard's UI disappeared after submit and the user
    # had no record in the chat of what they picked.
    answer_text = _format_answer_for_transcript(payload, target)
    user_answer_message = append_message(
        chat_session_id=session_id,
        role="user",
        content=answer_text,
        metadata_json=json.dumps({
            "_clarification_answer_for": clarification_id,
            "selected_option_ids": list(payload.selected_option_ids or []),
            "free_text": payload.free_text,
        }, ensure_ascii=False),
    )

    # 3. Resume the graph. resume_with_clarification_answer handles
    #    saver_lock + status transitions + downstream interrupts.
    turn_result: TurnResult = resume_with_clarification_answer(
        planner_run_id=target["id"],
        answer={
            "clarification_id": clarification_id,
            "selected_option_ids": list(payload.selected_option_ids),
            "free_text": payload.free_text,
        },
    )

    # 4. Persist the planner's continuation assistant message just like
    #    api/sessions.post_message does. The user's answer was already
    #    persisted above as user_answer_message.
    assistant_metadata_json = (
        json.dumps(turn_result.metadata, ensure_ascii=False)
        if turn_result.metadata
        else None
    )
    assistant_message = append_message(
        chat_session_id=session_id,
        role="assistant",
        content=turn_result.assistant_content,
        metadata_json=assistant_metadata_json,
    )
    persisted_tool_calls: list[ToolCallRecord] = []
    for tool_call in turn_result.tool_calls:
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

    pending_confirmation = None
    planner_pending_id = (turn_result.metadata or {}).get("_planner_pending_confirmation_id")
    if planner_pending_id:
        confirmation_row = get_confirmation(current_user.id, str(planner_pending_id))
        if confirmation_row is not None:
            pending_confirmation = _serialize_confirmation(confirmation_row)

    # 5. Return ClarificationResumeResponse with both the user's persisted
    #    answer message AND the planner's continuation. Frontend appends
    #    both to the transcript so the user sees their answer in chat.
    session_row = get_chat_session(current_user.id, session_id)
    if session_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return ClarificationResumeResponse(
        session=_serialize_session(session_row),
        user_message=_serialize_message(user_answer_message),
        assistant_message=_serialize_message(assistant_message),
        tool_calls=persisted_tool_calls,
        pending_confirmation=pending_confirmation,
    )
