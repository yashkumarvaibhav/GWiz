"""Planner entry point: process_turn.

Phase 7 M2.3. See PHASE_7_PLAN_V3.md §I (failure semantics) + §J.2
(lock ordering).

Responsibilities:
- Create a planner_runs row keyed on user_message_id (PHASE-07.15).
- Invoke the LangGraph planner with thread_id = "{session_id}:{user_msg_id}"
  and recursion_limit set on invoke (PHASE-07 P1.4).
- Hold the global saver lock for the duration of graph.invoke (PHASE-07.24).
- If bypass: short-circuit to handle_chat_turn (simple loop) and mark
  the run completed with reason="bypassed".
- On planner failure (RecursionError, ProviderUnavailableError,
  PlannerStructuredOutputError, generic Exception): silent fallback to
  handle_chat_turn + telemetry event + planner_runs.status=failed +
  TurnResult.metadata["_planner_fallback"]=True (PHASE-07.08).
- GraphInterrupt propagates upward — it is control flow, NOT a failure
  (PHASE-07 P1.3). The clarification/confirmation endpoint will resume
  via Command(resume=...) in M4.

M2.3 with M2.2's always-bypass: every call goes through the bypass
short-circuit. The full planner path (interrupt handling, fallback,
synthesize) is structurally in place but never exercised. M3 fills
in real planning.
"""

from __future__ import annotations

import logging
from typing import Any

from langgraph.errors import GraphInterrupt

from backend.agents.planner_graph import (
    PlannerState,
    STATE_SCHEMA_VERSION,
    build_planner_graph,
)
from backend.agents.saver import get_checkpointer, saver_lock
from backend.chat_engine import TurnResult, handle_chat_turn
from backend.llm.providers import (
    PlannerStructuredOutputError,
    ProviderUnavailableError,
)
from backend.persistence.planner_runs import (
    create_planner_run,
    get_planner_run,
    list_pending_runs,
    update_status,
)


logger = logging.getLogger(__name__)


# Planner recursion limit — backstop only; the real control is the step
# counter inside check_progress (M3.4). Per PHASE_7_PLAN_V3 risk table.
PLANNER_RECURSION_LIMIT = 25


# Compiled-graph singleton. Built lazily on first use so import-time
# wiring doesn't require the SqliteSaver to be ready yet.
_graph: Any | None = None


def _delete_checkpoint_rows_for_thread(connection: Any, thread_id: str) -> None:
    """Delete LangGraph checkpoint rows across supported sqlite schemas."""
    import sqlite3

    connection.execute("DELETE FROM checkpoints WHERE thread_id = ?", (thread_id,))
    for table in ("writes", "checkpoint_writes"):
        try:
            connection.execute(
                f"DELETE FROM {table} WHERE thread_id = ?",  # noqa: S608  Fixed table names. All values are bound.
                (thread_id,),
            )
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower():
                raise


def _get_graph() -> Any:
    global _graph
    if _graph is None:
        _graph = build_planner_graph(checkpointer=get_checkpointer())
    return _graph


def _reset_for_tests() -> None:
    """Test escape hatch — re-build the graph against whatever saver setup
    has been re-initialized for the current test."""
    global _graph
    _graph = None


def process_turn(
    *,
    user_id: str,
    user_email: str,
    granted_scopes: list[str],
    session_id: str,
    user_message_id: str,
    prompt: str,
    conversation_history: list[dict[str, Any]],
) -> TurnResult:
    """Run a chat turn through the planner.

    Always returns a TurnResult. The caller (api/sessions.py) persists
    the assistant message and the post-turn confirmations/tool_calls
    as today.

    Caller MUST hold the per-session RLock before calling this function
    (PHASE-07.24 acquisition order).
    """
    # Cancel any abandoned clarifications before starting a new turn
    # (PHASE-07.14 invariant I2). M2.3 implements the bookkeeping; M4.1
    # adds the actual delete_thread calls when checkpoints exist.
    _cancel_pending_clarifications_for_session(session_id)

    # Create the planner_runs row up front so a fallback path can still
    # find it and mark it failed/abandoned. PK = user_message_id per
    # PHASE-07.15 / PHASE-07.17.
    planner_run = create_planner_run(
        run_id=user_message_id,
        user_id=user_id,
        chat_session_id=session_id,
        user_message_id=user_message_id,
    )

    # Staged attachments → always run the simple loop, never the multi-step
    # planner. Acting on an attachment (read it, upload it, upload-then-email
    # the link) is a tightly-coupled sequence where each tool needs the prior
    # tool's result in the SAME context. The planner's isolated sub-turns
    # break that: a step sees the global intent, over-reaches into the next
    # step's work, burns its tool budget, and its limit message masks the
    # tool that actually succeeded — so synthesize fabricates a failure even
    # though the upload went through. The simple loop does the whole thing in
    # one grounded turn. See uploads_store + chat_engine attachment tools.
    from backend.chat_engine import _extract_turn_attachments
    from backend.services.uploads_store import get_readable_upload

    history_dicts = [dict(m) for m in conversation_history]
    has_staged_attachment = any(
        get_readable_upload(user_id, item["upload_id"]) is not None
        for item in _extract_turn_attachments(history_dicts)
    )
    if has_staged_attachment:
        update_status(
            run_id=planner_run["id"],
            next_status="completed",
            metadata={"completion_reason": "bypassed", "bypass_reason": "staged_attachment"},
        )
        return handle_chat_turn(
            user_id=user_id,
            user_email=user_email,
            granted_scopes=granted_scopes,
            user_message=prompt,
            conversation_history=conversation_history,
        )

    thread_id = planner_run["thread_id"]
    initial_state: PlannerState = {
        "state_schema_version": STATE_SCHEMA_VERSION,
        "user_id": user_id,
        "user_email": user_email,
        "granted_scopes": list(granted_scopes),
        "session_id": session_id,
        "user_message_id": user_message_id,
        "prompt": prompt,
        # Codex #4 + Bug 1: prior conversation flows into PlannerState so
        # decompose / plan / execute_step all see what "him" / "that" / etc.
        # refer to. We dump to plain dicts so the saver can JSON-serialize
        # the state (sqlite3.Row → dict).
        "conversation_history": [dict(m) for m in conversation_history],
    }
    invoke_config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": PLANNER_RECURSION_LIMIT,
    }

    graph = _get_graph()
    try:
        with saver_lock():
            if get_planner_run(planner_run["id"]) is None:
                raise LookupError("Planner run was removed before execution")
            result = graph.invoke(initial_state, config=invoke_config)
    except GraphInterrupt as interrupt_exc:
        # Direct-raise path (rarer in langgraph 1.x; usually surfaces via
        # __interrupt__ in the result dict — handled below). Reuse the
        # same handler so the API contract is uniform.
        payload = _extract_interrupt_payload(interrupt_exc)
        return _handle_interrupt(planner_run, payload)
    except Exception as exc:
        # Any other exception is a planner failure. Silent fallback to
        # the simple loop + loud telemetry. PHASE-07.08.
        category = _classify_failure(exc)
        logger.warning(
            "planner_fallback category=%s thread_id=%s user_id=%s",
            category, thread_id, user_id,
            exc_info=True,
        )
        update_status(
            run_id=planner_run["id"],
            next_status="failed",
            metadata={"failure_category": category, "failure_message": str(exc)[:200]},
        )
        fallback_result = handle_chat_turn(
            user_id=user_id,
            user_email=user_email,
            granted_scopes=granted_scopes,
            user_message=prompt,
            conversation_history=conversation_history,
        )
        # Tag the result so the caller / telemetry can see fallback fired.
        merged_metadata = dict(fallback_result.metadata or {})
        merged_metadata["_planner_fallback"] = True
        merged_metadata["_planner_fallback_category"] = category
        return TurnResult(
            assistant_content=fallback_result.assistant_content,
            tool_calls=fallback_result.tool_calls,
            pending_confirmation=fallback_result.pending_confirmation,
            metadata=merged_metadata,
        )

    # Phase 7 M4.1: LangGraph 1.x surfaces interrupts in the result dict
    # via the "__interrupt__" key. Detect and convert to a typed TurnResult
    # so api/sessions.py can render it without catching GraphInterrupt.
    interrupt_payload = result.get("__interrupt__")
    if interrupt_payload:
        return _handle_interrupt(planner_run, interrupt_payload)

    # Successful graph completion.
    bypass_decision = result.get("bypass_decision")
    if bypass_decision is not None and bypass_decision.bypass:
        # Bypass to simple loop. Mark run completed with reason; the
        # bypass itself is the expected M2.x behavior.
        update_status(
            run_id=planner_run["id"],
            next_status="completed",
            metadata={"completion_reason": "bypassed", "bypass_confidence": bypass_decision.confidence},
        )
        return handle_chat_turn(
            user_id=user_id,
            user_email=user_email,
            granted_scopes=granted_scopes,
            user_message=prompt,
            conversation_history=conversation_history,
        )

    # Real planner completion. M3.5 lands the synthesize node which
    # populates final_response. M2.3 with always-bypass never reaches
    # here, but the structure is in place for M3+.
    update_status(
        run_id=planner_run["id"],
        next_status="completed",
        metadata={"completion_reason": "synthesized"},
    )
    return _build_planner_turn_result(
        result,
        base_metadata={"_planner_used": True},
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_planner_turn_result(
    result: dict[str, Any],
    *,
    base_metadata: dict[str, Any],
) -> TurnResult:
    """Surface the planner's graph result as a TurnResult.

    Review fix Block #1: the prior version returned tool_calls=[] always.
    That blanked R1's tool_grounded signal AND lost the present_table
    tool_call_ids the frontend needs for provenance click-through.

    This helper:
    - Aggregates every sub-turn ToolExecution from step_results (each
      StepResult now carries the sub-turn's tool_calls — see
      planner_graph.py StepResult).
    - Folds final_structured_blocks onto metadata.structured_blocks so
      sessions.py's R6 telemetry + the frontend renderer pick them up
      identically to the simple-loop path.
    - Preserves caller-supplied base metadata keys (e.g.
      _planner_resumed, _planner_run_id) so existing API contracts
      keep working.
    """
    final_text = result.get("final_response") or ""
    final_blocks = result.get("final_structured_blocks") or []

    aggregated_tool_calls: list[Any] = []
    for sr in result.get("step_results") or []:
        # StepResult.tool_calls was added in this fix. It defaults to an
        # empty list so older state shapes (e.g. fallback runs that built
        # a StepResult by hand) still work.
        sub_calls = getattr(sr, "tool_calls", None) or []
        aggregated_tool_calls.extend(sub_calls)

    metadata = dict(base_metadata)
    if final_blocks:
        metadata["structured_blocks"] = list(final_blocks)

    return TurnResult(
        assistant_content=final_text,
        tool_calls=aggregated_tool_calls,
        metadata=metadata,
    )


def _extract_interrupt_payload(exc: GraphInterrupt) -> Any:
    """Pull the user-facing payload out of a GraphInterrupt exception."""
    args = exc.args
    if not args:
        return None
    first = args[0]
    # langgraph wraps payload in a list of Interrupt objects in some paths
    if isinstance(first, list) and first:
        first = first[0]
    if hasattr(first, "value"):
        return first.value
    return first


def _interrupt_kind(payload: Any) -> str:
    """Return 'clarify' | 'confirm' | 'unknown' for an interrupt payload."""
    if isinstance(payload, list) and payload:
        payload = payload[0]
    if hasattr(payload, "value"):
        payload = payload.value
    if isinstance(payload, dict):
        kind = payload.get("kind", "")
        if kind in ("single_choice", "multi_choice", "free_text", "confirm_danger"):
            return "clarify"
        if kind == "confirmation_request":
            return "confirm"
    return "unknown"


def _handle_interrupt(
    planner_run: dict[str, Any],
    payload: Any,
) -> TurnResult:
    """Convert a graph interrupt into a user-facing TurnResult.

    Updates planner_runs status to reflect the kind. Returns a TurnResult
    with structural metadata the API layer (M4.2/M4.3 wiring) and the
    frontend can consume.
    """
    # Unwrap multiple shapes:
    #   - list-of-Interrupt → first item
    #   - Interrupt object   → .value attribute
    #   - dict with "value"  → value (langgraph sometimes wraps as
    #     {"value": {...}, "resumable": True})
    raw = payload
    if isinstance(raw, list) and raw:
        raw = raw[0]
    if hasattr(raw, "value"):
        raw = raw.value
    if isinstance(raw, dict) and "value" in raw and "kind" not in raw:
        # outer wrapper; unwrap once
        raw = raw["value"]
    if not isinstance(raw, dict):
        raw = {"kind": "unknown", "raw": str(payload)[:200]}

    kind = _interrupt_kind(raw)
    run_id = planner_run["id"]
    if kind == "clarify":
        clarification_id = str(raw.get("clarification_id") or "")
        question = str(raw.get("question") or "")
        # Codex #7: stash the clarification payload (kind + options +
        # free_text_allowed + validation rules) in planner_runs.metadata
        # so the resume endpoint can validate the user's answer
        # server-side against an allowlist of option_ids. Otherwise the
        # endpoint trusts whatever the client posts.
        clarification_metadata = {
            "pending_clarification": {
                "clarification_id": clarification_id,
                "kind": raw.get("kind"),
                "options": [
                    {
                        "id": str(opt.get("id")),
                        "label": str(opt.get("label") or opt.get("id")),
                        "secondary": str(opt.get("secondary") or ""),
                    }
                    for opt in (raw.get("options") or [])
                    if isinstance(opt, dict) and opt.get("id")
                ],
                "option_ids": [
                    str(opt.get("id"))
                    for opt in (raw.get("options") or [])
                    if isinstance(opt, dict) and opt.get("id")
                ],
                "free_text_allowed": bool(raw.get("free_text_allowed", False)),
                "validation": dict(raw.get("validation") or {}),
            },
        }
        try:
            update_status(
                run_id=run_id,
                next_status="interrupted_clarify",
                pending_kind="clarify",
                pending_clarification_id=clarification_id or None,
                metadata=clarification_metadata,
            )
        except (ValueError, RuntimeError, LookupError) as exc:
            logger.warning("could not transition run %s to interrupted_clarify: %s", run_id, exc)
        return TurnResult(
            assistant_content=question or "I need a bit more information to continue.",
            tool_calls=[],
            metadata={
                "_planner_used": True,
                "_planner_clarification": raw,
                "_planner_run_id": run_id,
            },
        )
    if kind == "confirm":
        # execute_step already updated planner_runs.status to
        # interrupted_confirm + created the confirmation row. We just
        # surface a placeholder TurnResult — M4.2 wires the resume.
        return TurnResult(
            assistant_content="I prepared an action for review. Approve, edit, or cancel before anything runs.",
            tool_calls=[],
            metadata={
                "_planner_used": True,
                "_planner_pending_confirmation_id": str(raw.get("confirmation_id") or ""),
                "_planner_run_id": run_id,
            },
        )
    logger.warning("unknown interrupt kind from planner: %r", raw)
    return TurnResult(
        assistant_content="The planner paused unexpectedly. Please try again.",
        tool_calls=[],
        metadata={"_planner_unknown_interrupt": True, "_planner_run_id": run_id},
    )


def _classify_failure(exc: Exception) -> str:
    """Categorize a planner exception for telemetry + logging.

    Categories match PHASE_7_PLAN_V3.md §I failure ladder.
    """
    if isinstance(exc, RecursionError):
        return "planner_recursion_limit"
    if isinstance(exc, PlannerStructuredOutputError):
        return "planner_bad_output"
    if isinstance(exc, ProviderUnavailableError):
        return "planner_all_providers_down"
    return "planner_unexpected"


def resume_with_confirmation_decision(
    *,
    planner_run_id: str,
    confirmation_id: str,
    decision: str,
    original_argv: list[str],
    executed_argv: list[str] | None,
    preview: dict[str, Any],
    execution: dict[str, Any] | None,
) -> TurnResult:
    """Resume a paused planner after a confirmation is approved/edited/cancelled.

    Phase 7 M4.2. PHASE_7_PLAN_V3 §D. Called from POST /confirmations/{id}/
    approve, /edit, /cancel after the mutation has been executed (or
    explicitly denied) and the tool_call/execution rows have been persisted.

    The planner graph re-enters execute_step (where it interrupted),
    receives the typed ExecutionResult via Command(resume=...), captures
    a StepResult, and check_progress decides the next route.

    Returns the planner's next TurnResult (may itself be another interrupt
    if there are more clarification/confirmation steps remaining).
    """
    from langgraph.types import Command

    run = get_planner_run(planner_run_id)
    if run is None:
        raise LookupError(f"planner_run {planner_run_id} not found")
    if run["status"] != "interrupted_confirm":
        raise RuntimeError(
            f"planner_run {planner_run_id} is in status {run['status']!r}, "
            "not 'interrupted_confirm' — cannot resume with confirmation"
        )

    try:
        update_status(
            run_id=planner_run_id,
            next_status="running",
            pending_kind=None,
            pending_confirmation_id=None,
        )
    except (ValueError, RuntimeError, LookupError) as exc:
        logger.warning("could not mark run %s running before confirm resume: %s", planner_run_id, exc)

    resume_payload = {
        "kind": "confirmation_result",
        "confirmation_id": confirmation_id,
        "decision": decision,
        "original_argv": original_argv,
        "executed_argv": executed_argv,
        "preview": preview,
        "execution": execution,
    }

    graph = _get_graph()
    config = {
        "configurable": {"thread_id": run["thread_id"]},
        "recursion_limit": PLANNER_RECURSION_LIMIT,
    }
    try:
        with saver_lock():
            if get_planner_run(planner_run_id) is None:
                raise LookupError("Planner run was removed before execution")
            result = graph.invoke(Command(resume=resume_payload), config=config)
    except GraphInterrupt as interrupt_exc:
        return _handle_interrupt(run, _extract_interrupt_payload(interrupt_exc))
    except Exception as exc:
        category = _classify_failure(exc)
        logger.warning(
            "planner_confirm_resume_fallback category=%s run_id=%s",
            category, planner_run_id, exc_info=True,
        )
        try:
            update_status(
                run_id=planner_run_id,
                next_status="failed",
                metadata={"failure_category": category, "failure_message": str(exc)[:200],
                          "failure_context": "resume_with_confirmation_decision"},
            )
        except (ValueError, RuntimeError, LookupError):
            pass
        return TurnResult(
            assistant_content=(
                "I hit an unexpected error after the action ran. Please try "
                "your request again."
            ),
            tool_calls=[],
            metadata={
                "_planner_fallback": True,
                "_planner_fallback_category": category,
                "_planner_run_id": planner_run_id,
            },
        )

    interrupt_payload = result.get("__interrupt__")
    if interrupt_payload:
        return _handle_interrupt(run, interrupt_payload)

    try:
        update_status(
            run_id=planner_run_id,
            next_status="completed",
            metadata={"completion_reason": "resumed_via_confirmation"},
        )
    except (ValueError, RuntimeError, LookupError) as exc:
        logger.warning("could not mark run %s completed after confirm resume: %s", planner_run_id, exc)
    return _build_planner_turn_result(
        result,
        base_metadata={
            "_planner_used": True,
            "_planner_run_id": planner_run_id,
            "_planner_resumed": True,
        },
    )


def resume_with_clarification_answer(
    *,
    planner_run_id: str,
    answer: dict[str, Any],
) -> TurnResult:
    """Resume a paused graph with the user's clarification answer.

    Phase 7 M4.1. Called by POST /sessions/{sid}/clarifications/{cid}/answer
    after server-side validation of selected_option_ids + free_text.

    The graph re-enters the clarify node (where it interrupted), receives
    the answer via Command(resume=...), pops the ambiguity, and the
    conditional edge routes to the next clarify if any remain, otherwise
    to plan.

    Mark the run as 'running' BEFORE invoke so concurrent observers see
    consistent state. On a second/third interrupt (multi-clarification),
    _handle_interrupt re-marks it interrupted_clarify.
    """
    from langgraph.types import Command

    run = get_planner_run(planner_run_id)
    if run is None:
        raise LookupError(f"planner_run {planner_run_id} not found")
    if run["status"] != "interrupted_clarify":
        raise RuntimeError(
            f"planner_run {planner_run_id} is in status {run['status']!r}, "
            "not 'interrupted_clarify' — cannot resume with clarification"
        )

    try:
        update_status(
            run_id=planner_run_id,
            next_status="running",
            pending_kind=None,
            pending_clarification_id=None,
        )
    except (ValueError, RuntimeError, LookupError) as exc:
        logger.warning("could not mark run %s running before resume: %s", planner_run_id, exc)

    graph = _get_graph()
    config = {
        "configurable": {"thread_id": run["thread_id"]},
        "recursion_limit": PLANNER_RECURSION_LIMIT,
    }
    try:
        with saver_lock():
            if get_planner_run(planner_run_id) is None:
                raise LookupError("Planner run was removed before execution")
            result = graph.invoke(Command(resume=answer), config=config)
    except GraphInterrupt as interrupt_exc:
        return _handle_interrupt(run, _extract_interrupt_payload(interrupt_exc))
    except Exception as exc:
        category = _classify_failure(exc)
        logger.warning(
            "planner_resume_fallback category=%s run_id=%s",
            category, planner_run_id, exc_info=True,
        )
        try:
            update_status(
                run_id=planner_run_id,
                next_status="failed",
                metadata={"failure_category": category, "failure_message": str(exc)[:200],
                          "failure_context": "resume_with_clarification_answer"},
            )
        except (ValueError, RuntimeError, LookupError):
            pass
        # On resume failure, we don't have the original prompt anymore.
        # Surface a clear-but-bland recovery message.
        return TurnResult(
            assistant_content=(
                "I hit an unexpected error after you answered. Please try your "
                "request again."
            ),
            tool_calls=[],
            metadata={
                "_planner_fallback": True,
                "_planner_fallback_category": category,
                "_planner_run_id": planner_run_id,
            },
        )

    # Successful resume — may have hit another interrupt or completed.
    interrupt_payload = result.get("__interrupt__")
    if interrupt_payload:
        return _handle_interrupt(run, interrupt_payload)

    try:
        update_status(
            run_id=planner_run_id,
            next_status="completed",
            metadata={"completion_reason": "resumed_via_clarification"},
        )
    except (ValueError, RuntimeError, LookupError) as exc:
        logger.warning("could not mark run %s completed after resume: %s", planner_run_id, exc)
    return _build_planner_turn_result(
        result,
        base_metadata={
            "_planner_used": True,
            "_planner_run_id": planner_run_id,
            "_planner_resumed": True,
        },
    )


def _cancel_pending_clarifications_for_session(session_id: str) -> None:
    """Mark in-flight interrupted_clarify runs as abandoned + drop their
    LangGraph checkpoints.

    New user turns supersede any pending clarification (PHASE-07.14).
    Codex #6 fix: also call saver.delete_thread() so the checkpoint
    state doesn't leak forever. Earlier code marked the run abandoned
    but kept the checkpoint rows.
    """
    pending = list_pending_runs(session_id)
    for run in pending:
        if run["status"] != "interrupted_clarify":
            # Confirmation interrupts are NOT auto-cancelled (I2 narrowed).
            # Leave interrupted_confirm runs alone; the frontend already
            # blocks chat input while a confirmation is pending.
            continue
        try:
            update_status(
                run_id=run["id"],
                next_status="abandoned",
                metadata={"abandoned_reason": "superseded_by_new_turn"},
            )
        except (LookupError, RuntimeError, ValueError) as exc:
            # If a concurrent path already moved the row, swallow — the
            # important thing is that we don't double-process this run.
            logger.warning("could not abandon planner_run %s: %s", run["id"], exc)
            continue
        # Codex #6: drop the LangGraph checkpoint for this thread so the
        # SqliteSaver doesn't keep orphaned rows. Best-effort; failures
        # here don't matter for the user-visible turn.
        _drop_checkpoint_for_thread(run["thread_id"])


def _drop_checkpoint_for_thread(thread_id: str) -> None:
    """Drop all LangGraph checkpoint rows for a thread_id. Tolerates
    missing delete_thread method on older langgraph versions and
    silently no-ops if the saver isn't initialized."""
    try:
        saver = get_checkpointer()
    except RuntimeError:
        return  # saver not initialized (likely test path); nothing to drop
    try:
        with saver_lock():
            # Newer langgraph exposes delete_thread directly
            if hasattr(saver, "delete_thread"):
                try:
                    saver.delete_thread(thread_id)
                    return
                except Exception as exc:
                    logger.warning(
                        "saver.delete_thread(%s) failed; falling back to direct DELETE: %s",
                        thread_id, exc,
                    )
            # Fallback: direct DELETE on the checkpoint tables. We rely
            # on the saver's connection to be the shared one.
            from backend.persistence.db import connect
            with connect() as conn:
                _delete_checkpoint_rows_for_thread(conn, thread_id)
                conn.commit()
    except Exception as exc:  # pragma: no cover — defensive
        logger.warning("could not drop checkpoints for thread %s: %s", thread_id, exc)
