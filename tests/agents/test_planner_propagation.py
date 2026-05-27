"""Tests for the planner-mode tool_calls + structured_blocks propagation
fix flagged in the post-PR-3 review.

Review claim (Block #1): "planner.py:230 returns tool_calls=[] even when
metadata.structured_blocks exists. Then sessions.py:303 computes
tool_grounded from that empty list, so it becomes false, and sessions.py
persists no tool calls. R1 recheck does not arm in planner mode, and
frontend provenance can point to tool IDs that are not durably stored."

The fix:
- StepResult.tool_calls carries the sub-turn's ToolExecutions.
- planner.py's _build_planner_turn_result aggregates them and surfaces on
  TurnResult.tool_calls.
- Confirmation and clarification resume paths use the same helper so they
  preserve tool_calls + structured_blocks (review Block #3).
"""

from __future__ import annotations

from typing import Any

from backend.agents.planner import _build_planner_turn_result
from backend.agents.planner_graph import PlanStep, StepResult
from backend.chat_engine import ToolExecution, compute_tool_grounded


def _fake_block() -> dict[str, Any]:
    return {
        "title": "GRS marks",
        "columns": [{"key": "grade", "label": "Grade"}],
        "rows": [{"cells": {"grade": {"value": 30, "source": {"tool_call_id": "tc-x", "json_path": "$.x"}}}}],
        "notes": None,
        "source_tool_call_ids": ["tc-x"],
    }


def _read_only_tc(call_id: str = "tc-compose") -> ToolExecution:
    return ToolExecution(
        tool="gws_compose",
        argv=["classroom", "grade_summary", "--course", "c1"],
        result_json={"coursework": []},
        exit_code=0,
        duration_ms=1,
        id=call_id,
    )


def test_build_turn_result_aggregates_tool_calls_from_step_results():
    """Planner-mode completion must surface the sub-turn ToolExecutions
    so sessions.py persists them AND compute_tool_grounded(turn.tool_calls)
    returns True for the next turn."""
    sr1 = StepResult(
        step_id="s1", final_text="...",
        tool_calls=[_read_only_tc("tc-1")],
        structured_blocks=[_fake_block()],
    )
    sr2 = StepResult(
        step_id="s2", final_text="...",
        tool_calls=[_read_only_tc("tc-2")],
    )
    result = {
        "final_response": "All done.",
        "final_structured_blocks": [_fake_block()],
        "step_results": [sr1, sr2],
    }
    tr = _build_planner_turn_result(result, base_metadata={"_planner_used": True})

    # All sub-turn ToolExecutions surface on the planner's TurnResult.
    assert [tc.id for tc in tr.tool_calls] == ["tc-1", "tc-2"]
    # R1's tool_grounded signal arms correctly for the NEXT turn.
    assert compute_tool_grounded(tr.tool_calls) is True
    # Structured blocks ride on metadata.
    assert tr.metadata is not None
    assert len(tr.metadata["structured_blocks"]) == 1
    # Caller's base_metadata is preserved.
    assert tr.metadata["_planner_used"] is True


def test_build_turn_result_empty_step_results_yields_empty_tool_calls():
    """No steps ran → no tool calls, no structured_blocks key on metadata.
    Caller's base_metadata is the only metadata content."""
    result = {"final_response": "Nothing to do.", "step_results": []}
    tr = _build_planner_turn_result(result, base_metadata={"_planner_used": True, "_planner_resumed": True})
    assert tr.tool_calls == []
    assert tr.metadata == {"_planner_used": True, "_planner_resumed": True}
    assert compute_tool_grounded(tr.tool_calls) is False


def test_build_turn_result_preserves_resume_metadata():
    """Resume paths pass extra base_metadata flags — _planner_resumed,
    _planner_run_id. Those must survive the merge with structured_blocks."""
    sr = StepResult(
        step_id="s1", final_text="...",
        tool_calls=[_read_only_tc("tc-resume")],
        structured_blocks=[_fake_block()],
    )
    result = {
        "final_response": "Resumed.",
        "final_structured_blocks": [_fake_block()],
        "step_results": [sr],
    }
    tr = _build_planner_turn_result(
        result,
        base_metadata={
            "_planner_used": True,
            "_planner_run_id": "run-123",
            "_planner_resumed": True,
        },
    )
    assert tr.metadata["_planner_run_id"] == "run-123"
    assert tr.metadata["_planner_resumed"] is True
    assert tr.metadata["_planner_used"] is True
    assert len(tr.metadata["structured_blocks"]) == 1
    assert len(tr.tool_calls) == 1
    assert tr.tool_calls[0].id == "tc-resume"


def test_build_turn_result_tolerates_legacy_step_results_without_tool_calls():
    """Defensive: a StepResult constructed by the planner's failure paths
    (or by an older fallback handler) may not carry tool_calls. The
    aggregator must not crash."""
    legacy_sr = StepResult(step_id="s1", final_text="legacy")
    # Force-strip the attribute so getattr returns None — simulates a
    # truly legacy state shape.
    delattr(legacy_sr, "tool_calls")  # type: ignore[arg-type]
    result = {"final_response": "ok", "step_results": [legacy_sr]}
    tr = _build_planner_turn_result(result, base_metadata={"_planner_used": True})
    assert tr.tool_calls == []
