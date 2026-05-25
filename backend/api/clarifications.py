"""POST /sessions/{sid}/clarifications/{cid}/answer — resume a paused planner.

Phase 7 M4.1. PHASE_7_PLAN_V3 §E.

When the planner's clarify node interrupts, the frontend renders a card
the user can answer. The card POSTs here with the typed ClarificationAnswer.
This endpoint:
- Validates the user owns the session.
- Locates the corresponding planner_run in 'interrupted_clarify' state.
- Validates option IDs against the saved clarification payload
  (M4.1 ships free_text + simple option lists; multi_choice/danger
  validation rounds out in M4.3 when the schema gets richer).
- Resumes the graph via planner.resume_with_clarification_answer().
- Persists the assistant message and returns the same PostMessageResponse
  shape the chat turn endpoint uses, so the frontend can treat it as a
  normal turn completion.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.api.sessions import _serialize_message, _serialize_session, _serialize_tool_call
from backend.chat_engine import TurnResult
from backend.dependencies import CurrentUser, get_current_user
from backend.models.schemas import ChatSessionSummary, StoredMessage, ToolCallRecord
from backend.persistence.db import (
    append_message,
    create_tool_call,
    get_chat_session,
)
from backend.persistence.planner_runs import get_planner_run


router = APIRouter(prefix="/sessions", tags=["clarifications"])


class ClarificationAnswer(BaseModel):
    """Typed payload posted by the frontend's <ClarificationCard>."""
    selected_option_ids: list[str] = Field(default_factory=list)
    free_text: str | None = None


def _validate_clarification_answer(planner_run: dict, payload: "ClarificationAnswer") -> None:
    """Codex #7: enforce the option-ID allowlist + kind-specific rules.

    Reads the pending_clarification block we stashed into
    planner_runs.metadata_json when the clarify node interrupted.
    Raises HTTPException(400) on validation failure.

    If metadata is missing (legacy runs from before this fix), we fall
    back to permissive behavior — the legacy contract.
    """
    raw_meta = planner_run.get("metadata_json")
    if not raw_meta:
        return
    try:
        meta = json.loads(str(raw_meta))
    except (json.JSONDecodeError, TypeError):
        return
    pending = (meta or {}).get("pending_clarification")
    if not isinstance(pending, dict):
        return
    kind = str(pending.get("kind") or "")
    allowlist = set(pending.get("option_ids") or [])
    free_text_allowed = bool(pending.get("free_text_allowed", False))

    submitted_ids = set(payload.selected_option_ids or [])
    free_text = (payload.free_text or "").strip()

    # Reject forged option IDs (the load-bearing safety check)
    if allowlist and submitted_ids and not submitted_ids.issubset(allowlist):
        forged = submitted_ids - allowlist
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Submitted option IDs not in allowlist: {sorted(forged)}",
        )

    # Kind-specific shape rules
    if kind == "single_choice":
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
        min_sel = int(validation.get("min_selections", 1))
        max_sel = validation.get("max_selections")
        if len(submitted_ids) < min_sel:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"multi_choice requires at least {min_sel} selection(s); got {len(submitted_ids)}.",
            )
        if max_sel is not None and len(submitted_ids) > int(max_sel):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"multi_choice allows at most {max_sel} selection(s); got {len(submitted_ids)}.",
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


class ClarificationResumeResponse(BaseModel):
    """Response shape after a clarification answer resumes the planner.

    Distinct from PostMessageResponse because no NEW user_message is
    created — the answer is a sub-event of the original turn. We surface
    the new assistant message + any tool calls + session state.
    """
    session: ChatSessionSummary
    assistant_message: StoredMessage
    tool_calls: list[ToolCallRecord]


@router.post(
    "/{session_id}/clarifications/{clarification_id}/answer",
    response_model=ClarificationResumeResponse,
)
def submit_clarification_answer(
    session_id: str,
    clarification_id: str,
    payload: ClarificationAnswer,
    current_user: CurrentUser = Depends(get_current_user),
) -> PostMessageResponse:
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

    # 4. Persist the assistant message just like api/sessions.post_message
    #    does. The clarification answer itself is NOT persisted as a user
    #    message — it's metadata on the existing turn, not a new turn.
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
        )
        persisted_tool_calls.append(_serialize_tool_call(tool_call_row))

    # 5. Return ClarificationResumeResponse (no user_message — the
    #    clarification answer is a sub-event of the original turn, not
    #    a new turn).
    session_row = get_chat_session(current_user.id, session_id)
    return ClarificationResumeResponse(
        session=_serialize_session(session_row),
        assistant_message=_serialize_message(assistant_message),
        tool_calls=persisted_tool_calls,
    )
