"""Tests for the M2.2 planner graph skeleton.

Verifies:
- The graph compiles without errors.
- An invocation goes decompose_classify → bypass → END (no other nodes hit).
- The bypass decision lands in state with the expected confidence + reason.
- The state schema version is populated.
- Reaching any unimplemented node raises NotImplementedError loudly (so a
  bug in the bypass routing surfaces immediately, not later).
- The graph works with no checkpointer (test mode) and with a checkpointer
  (production mode).
"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from backend.agents.planner_graph import (
    STATE_SCHEMA_VERSION,
    BypassDecision,
    PlannerState,
    build_planner_graph,
    clarify,
    execute_step,
    plan,
    synthesize,
)


# ---------------------------------------------------------------------------
# Compilation + always-bypass behavior
# ---------------------------------------------------------------------------


def test_graph_compiles_without_checkpointer() -> None:
    graph = build_planner_graph()
    assert graph is not None


def test_graph_compiles_with_checkpointer() -> None:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    graph = build_planner_graph(checkpointer=saver)
    assert graph is not None


def test_invocation_goes_through_bypass_path_and_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The graph short-circuits to END when bypass=True.

    Originally written for the M2.2 stub. After M3.3 the real
    decompose_classify can call Gemini; force the safe-default path
    (no provider configured → bypass=True) so this test stays
    deterministic and doesn't make a network call when GEMINI_API_KEY
    happens to be set in the test env.
    """
    import backend.agents.planner_graph as planner_graph_module
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: None)

    graph = build_planner_graph()
    state: PlannerState = {
        "user_id": "u1",
        "session_id": "s1",
        "user_message_id": "m1",
        "prompt": "What time is it in Tokyo?",
    }
    result = graph.invoke(state)

    decision = result.get("bypass_decision")
    assert decision is not None
    assert decision.bypass is True
    assert decision.confidence == 1.0
    assert "no LLM provider" in decision.reason
    assert result.get("state_schema_version") == STATE_SCHEMA_VERSION


def test_invocation_with_checkpointer_persists_thread() -> None:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    graph = build_planner_graph(checkpointer=saver)
    state: PlannerState = {
        "user_id": "u1",
        "session_id": "s1",
        "user_message_id": "m1",
        "prompt": "x",
    }
    config = {"configurable": {"thread_id": "test-thread-1"}}
    result = graph.invoke(state, config=config)
    assert result.get("bypass_decision") is not None

    # A checkpoint snapshot should exist after invoke.
    snapshot = saver.get_tuple(config)
    assert snapshot is not None


# ---------------------------------------------------------------------------
# Unimplemented nodes must raise loudly
# ---------------------------------------------------------------------------


def test_clarify_node_raises_not_implemented() -> None:
    with pytest.raises(NotImplementedError, match="clarify"):
        clarify({})  # type: ignore[arg-type]


def test_plan_node_raises_not_implemented() -> None:
    with pytest.raises(NotImplementedError, match="plan"):
        plan({})  # type: ignore[arg-type]


def test_execute_step_raises_not_implemented() -> None:
    with pytest.raises(NotImplementedError, match="execute_step"):
        execute_step({})  # type: ignore[arg-type]


def test_synthesize_raises_not_implemented() -> None:
    with pytest.raises(NotImplementedError, match="synthesize"):
        synthesize({})  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Confirm that a forced non-bypass would route into the clarify branch
# (proves the conditional edges are wired correctly)
# ---------------------------------------------------------------------------


def test_non_bypass_would_route_to_clarification_branch() -> None:
    """Simulate the route function directly with bypass=False; assert it
    routes to check_clarification rather than bypass. This is a unit test
    of the conditional edge, not a graph invoke (which would hit the
    unimplemented plan/execute_step nodes)."""
    from backend.agents.planner_graph import _bypass_route, _clarification_route
    from backend.agents.planner_graph import Ambiguity

    non_bypass: PlannerState = {
        "bypass_decision": BypassDecision(bypass=False, confidence=0.9),
        "ambiguities": [],
    }
    assert _bypass_route(non_bypass) == "check_clarification"
    assert _clarification_route(non_bypass) == "plan"

    with_amb: PlannerState = {
        "bypass_decision": BypassDecision(bypass=False, confidence=0.9),
        "ambiguities": [Ambiguity(ambiguity_id="a1", summary="which Priya?")],
    }
    assert _clarification_route(with_amb) == "clarify"


def test_state_schema_version_is_exposed() -> None:
    assert STATE_SCHEMA_VERSION == 1
