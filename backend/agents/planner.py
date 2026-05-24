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

    thread_id = planner_run["thread_id"]
    initial_state: PlannerState = {
        "state_schema_version": STATE_SCHEMA_VERSION,
        "user_id": user_id,
        "session_id": session_id,
        "user_message_id": user_message_id,
        "prompt": prompt,
    }
    invoke_config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": PLANNER_RECURSION_LIMIT,
    }

    graph = _get_graph()
    try:
        with saver_lock():
            result = graph.invoke(initial_state, config=invoke_config)
    except GraphInterrupt:
        # Some langgraph paths still raise GraphInterrupt directly. Re-raise
        # so the caller (api/sessions.py, eventually clarifications.py)
        # can surface the question to the user.
        raise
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

    # Phase 7 M3.5: LangGraph 1.x surfaces interrupts in the result dict
    # via the "__interrupt__" key rather than raising. Detect and re-raise
    # GraphInterrupt so the API layer (M4.1/M4.2) gets a uniform contract.
    interrupt_payload = result.get("__interrupt__")
    if interrupt_payload:
        raise GraphInterrupt(interrupt_payload)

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
    final_text = result.get("final_response") or ""
    update_status(
        run_id=planner_run["id"],
        next_status="completed",
        metadata={"completion_reason": "synthesized"},
    )
    return TurnResult(
        assistant_content=final_text,
        tool_calls=[],
        metadata={"_planner_used": True},
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


def _cancel_pending_clarifications_for_session(session_id: str) -> None:
    """Mark in-flight interrupted_clarify runs as abandoned.

    New user turns supersede any pending clarification (PHASE-07.14).
    M2.3 records the abandonment; M4.1 adds saver.delete_thread() once
    interrupt-saved checkpoints exist.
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
