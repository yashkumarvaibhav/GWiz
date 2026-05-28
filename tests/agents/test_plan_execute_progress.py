"""Tests for M3.4 — plan, execute_step, check_progress + idempotent confirmation.

Phase 7 M3.4. Verifies the heart of real planning:
- plan node calls generate_structured with PlanOutput; returns state
  updates with PlanSteps + reset accumulators.
- execute_step delegates to _run_existing_turn_path; captures the
  StepResult; increments current_step_index.
- execute_step on a mutation creates a confirmation row idempotently
  via the nonce mechanism; second invocation with same nonce returns
  the same row (no duplicate).
- check_progress routes correctly: 'continue' → execute_step, 'replan' →
  plan, 'synthesize' → synthesize. Hard cap at MAX_PLANNER_STEPS forces
  synthesize even if the LLM says 'continue'.
- _progress_route safe-defaults to synthesize when decision missing.
- compute_confirmation_nonce is stable across runs and sensitive to
  step_id / preview changes.
- 100-replay test: get_or_create_confirmation_for_planner_step with
  the same nonce 100 times → exactly 1 row (PHASE-07.18 contract).
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

import backend.agents.planner_graph as planner_graph_module
from backend.agents.planner_graph import (
    IntentItem,
    MAX_PLANNER_STEPS,
    PlanOutput,
    PlanStep,
    PlanStepOutput,
    ProgressDecisionOutput,
    StepResult,
    _progress_route,
    check_progress,
    execute_step,
    plan,
)
from backend.chat_engine import TurnResult, ToolExecution
from backend.config.config import get_settings
from backend.persistence.db import (
    compute_confirmation_nonce,
    connect,
    get_or_create_confirmation_for_planner_step,
    initialize_database,
)


@pytest.fixture
def temp_db(monkeypatch: pytest.MonkeyPatch) -> Path:
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "m34.db"
    get_settings.cache_clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "database_path", db_path, raising=True)
    initialize_database()
    yield db_path
    get_settings.cache_clear()


def _seed_user_session_message(
    conn: sqlite3.Connection, user_id: str = "u1", session_id: str = "s1", message_id: str = "m1"
) -> None:
    now = datetime.now(UTC).isoformat()
    conn.execute(
        "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, user_id + "-sub", f"{user_id}@x.x", user_id, None, now),
    )
    conn.execute(
        "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (session_id, user_id, "T", now, now),
    )
    conn.execute(
        "INSERT INTO messages (id, chat_session_id, role, content, ts) "
        "VALUES (?, ?, ?, ?, ?)",
        (message_id, session_id, "user", "hi", now),
    )
    conn.commit()


class _ScriptedProvider:
    """Tiny fake LLM provider returning canned structured outputs per call.

    Each entry in script is a BaseModel instance to return for the
    corresponding generate_structured() call.
    """

    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.calls: list[dict] = []

    def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
        self.calls.append({"schema": schema, "contents": contents})
        if not self.script:
            raise RuntimeError("scripted provider out of canned responses")
        return self.script.pop(0)

    def generate_content(self, **kwargs):  # pragma: no cover
        raise NotImplementedError


# ---------------------------------------------------------------------------
# plan node
# ---------------------------------------------------------------------------


def test_plan_calls_provider_and_returns_ordered_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _ScriptedProvider([
        PlanOutput(steps=[
            PlanStepOutput(step_id="s1", description="list courses",
                           sub_prompt="list my classroom courses"),
            PlanStepOutput(step_id="s2", description="get coursework",
                           sub_prompt="for each course, list coursework due in the next 7 days"),
        ]),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    state = {
        "prompt": "help me prepare for next week's exams",
        "intent_inventory": [
            IntentItem(intent_id="i1", intent_type="list_classroom_courses",
                       confidence=0.9, description="enumerate active courses"),
        ],
    }
    result = plan(state)  # type: ignore[arg-type]
    assert len(result["plan"]) == 2
    assert result["plan"][0].step_id == "s1"
    assert result["plan"][1].sub_prompt.startswith("for each course")
    assert result["current_step_index"] == 0
    assert result["step_results"] == []


def test_plan_with_no_provider_returns_empty_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    # autouse fixture sets provider to None; plan returns empty so
    # check_progress immediately synthesizes.
    state = {"prompt": "x", "intent_inventory": []}
    result = plan(state)  # type: ignore[arg-type]
    assert result["plan"] == []
    assert result["current_step_index"] == 0


# ---------------------------------------------------------------------------
# execute_step node
# ---------------------------------------------------------------------------


def test_execute_step_delegates_and_captures_result(
    monkeypatch: pytest.MonkeyPatch, temp_db: Path
) -> None:
    conn = connect()
    try:
        _seed_user_session_message(conn)
    finally:
        conn.close()

    captured: dict = {}

    def stub_run(**kwargs):
        captured.update(kwargs)
        return TurnResult(
            assistant_content="step output text",
            tool_calls=[ToolExecution(tool="gws_exec", argv=["gmail", "users", "messages", "list"],
                                       result_json={"messages": []}, exit_code=0, duration_ms=10)],
        )

    import backend.chat_engine as chat_engine_module
    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", stub_run)

    plan_steps = [PlanStep(step_id="s1", description="list", sub_prompt="list my emails")]
    state = {
        "user_id": "u1", "session_id": "s1", "user_message_id": "m1",
        "prompt": "original", "plan": plan_steps, "current_step_index": 0, "step_results": [],
    }
    result = execute_step(state)  # type: ignore[arg-type]

    # Sub-turn was called with the step's sub_prompt, not the original
    assert captured["user_message"] == "list my emails"
    assert captured["parent_user_message_id"] == "m1"

    assert len(result["step_results"]) == 1
    sr = result["step_results"][0]
    assert sr.step_id == "s1"
    assert sr.final_text == "step output text"
    assert "gws_exec" in sr.tool_calls_summary
    assert result["current_step_index"] == 1


def test_execute_step_propagates_structured_blocks(
    monkeypatch: pytest.MonkeyPatch, temp_db: Path
) -> None:
    """HALLUCINATION_MITIGATION_PLAN.md §5 R4 + §14 PR-2 #16: validated
    present_table blocks attached to the sub-turn's TurnResult.metadata
    must land on the resulting StepResult.structured_blocks so synthesize
    (PR-2 #17) can splice them by code rather than re-paraphrase."""
    conn = connect()
    try:
        _seed_user_session_message(conn)
    finally:
        conn.close()

    fake_block = {
        "title": "GRS marks",
        "columns": [{"key": "grade", "label": "Grade"}],
        "rows": [{"cells": {"grade": {"value": 30, "source": {"tool_call_id": "tc-x", "json_path": "$.x"}}}}],
        "notes": None,
        "source_tool_call_ids": ["tc-x"],
    }

    def stub_run(**kwargs):
        return TurnResult(
            assistant_content="GRS marks table.",
            tool_calls=[ToolExecution(tool="present_table", argv=[], result_json=fake_block,
                                       exit_code=0, duration_ms=0)],
            metadata={"structured_blocks": [fake_block]},
        )

    import backend.chat_engine as chat_engine_module
    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", stub_run)

    plan_steps = [PlanStep(step_id="s1", description="grades", sub_prompt="get GRS grades")]
    state = {
        "user_id": "u1", "session_id": "s1", "user_message_id": "m1",
        "prompt": "marks?", "plan": plan_steps, "current_step_index": 0, "step_results": [],
    }
    result = execute_step(state)  # type: ignore[arg-type]
    sr = result["step_results"][0]
    assert sr.structured_blocks == [fake_block]


def test_execute_step_handles_metadata_without_structured_blocks(
    monkeypatch: pytest.MonkeyPatch, temp_db: Path
) -> None:
    """Sub-turn with metadata but no structured_blocks key → empty list,
    not a crash. Also: metadata=None case (legacy) must still work."""
    conn = connect()
    try:
        _seed_user_session_message(conn)
    finally:
        conn.close()

    def stub_run(**kwargs):
        return TurnResult(
            assistant_content="text",
            tool_calls=[],
            metadata={"tool_grounded": False},
        )

    import backend.chat_engine as chat_engine_module
    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", stub_run)

    plan_steps = [PlanStep(step_id="s1", description="x", sub_prompt="x")]
    state = {
        "user_id": "u1", "session_id": "s1", "user_message_id": "m1",
        "prompt": "x", "plan": plan_steps, "current_step_index": 0, "step_results": [],
    }
    result = execute_step(state)  # type: ignore[arg-type]
    assert result["step_results"][0].structured_blocks == []


def test_execute_step_beyond_plan_end_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    state = {
        "user_id": "u1", "session_id": "s1", "user_message_id": "m1",
        "prompt": "x", "plan": [], "current_step_index": 0, "step_results": [],
    }
    result = execute_step(state)  # type: ignore[arg-type]
    assert result == {}


# ---------------------------------------------------------------------------
# check_progress node
# ---------------------------------------------------------------------------


def test_check_progress_synthesize_when_all_steps_done(monkeypatch: pytest.MonkeyPatch) -> None:
    state = {
        "prompt": "x",
        "plan": [PlanStep(step_id="s1", description="", sub_prompt="")],
        "current_step_index": 1,  # past end
        "step_results": [StepResult(step_id="s1", final_text="done")],
    }
    result = check_progress(state)  # type: ignore[arg-type]
    assert result["_progress_decision"] == "synthesize"
    assert "all plan steps" in result["_progress_reason"]


def test_check_progress_forces_synthesize_at_max_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    state = {
        "prompt": "x",
        "plan": [PlanStep(step_id=f"s{i}", description="", sub_prompt="") for i in range(20)],
        "current_step_index": MAX_PLANNER_STEPS,
        "step_results": [],
    }
    result = check_progress(state)  # type: ignore[arg-type]
    assert result["_progress_decision"] == "synthesize"
    assert "max" in result["_progress_reason"].lower()


def test_check_progress_continue_when_more_steps_remaining(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _ScriptedProvider([
        ProgressDecisionOutput(next_action="continue", reason="more steps to run"),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)
    state = {
        "prompt": "x",
        "plan": [
            PlanStep(step_id="s1", description="", sub_prompt=""),
            PlanStep(step_id="s2", description="", sub_prompt=""),
        ],
        "current_step_index": 1,
        "step_results": [StepResult(step_id="s1", final_text="partial")],
    }
    result = check_progress(state)  # type: ignore[arg-type]
    assert result["_progress_decision"] == "continue"


def test_check_progress_replan_routes_via_progress_function(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _ScriptedProvider([
        ProgressDecisionOutput(next_action="replan", reason="plan was wrong"),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)
    state = {
        "prompt": "x",
        "plan": [PlanStep(step_id="s1", description="", sub_prompt=""),
                 PlanStep(step_id="s2", description="", sub_prompt="")],
        "current_step_index": 1,
        "step_results": [],
    }
    decision = check_progress(state)  # type: ignore[arg-type]
    assert decision["_progress_decision"] == "replan"
    # Routing function maps the decision to the next node name
    state_with_decision = {**state, **decision}
    assert _progress_route(state_with_decision) == "plan"  # type: ignore[arg-type]


def test_progress_route_safe_default_to_synthesize() -> None:
    state = {}
    assert _progress_route(state) == "synthesize"  # type: ignore[arg-type]


def test_progress_route_continue_maps_to_execute_step() -> None:
    state = {"_progress_decision": "continue"}
    assert _progress_route(state) == "execute_step"  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Idempotent confirmation creation — the load-bearing PHASE-07.18 contract
# ---------------------------------------------------------------------------


def test_compute_confirmation_nonce_is_stable() -> None:
    preview = {"argv": ["gmail", "users", "messages", "send"], "to": "x@y.com"}
    n1 = compute_confirmation_nonce(planner_run_id="r1", step_id="s1", preview=preview)
    n2 = compute_confirmation_nonce(planner_run_id="r1", step_id="s1", preview=preview)
    assert n1 == n2


def test_compute_confirmation_nonce_changes_with_preview() -> None:
    p1 = {"to": "x@y.com"}
    p2 = {"to": "z@y.com"}
    n1 = compute_confirmation_nonce(planner_run_id="r1", step_id="s1", preview=p1)
    n2 = compute_confirmation_nonce(planner_run_id="r1", step_id="s1", preview=p2)
    assert n1 != n2


def test_compute_confirmation_nonce_changes_with_step_id() -> None:
    p = {"to": "x@y.com"}
    n1 = compute_confirmation_nonce(planner_run_id="r1", step_id="s1", preview=p)
    n2 = compute_confirmation_nonce(planner_run_id="r1", step_id="s2", preview=p)
    assert n1 != n2


def test_get_or_create_idempotent_100_replays(temp_db: Path) -> None:
    """The contract test PHASE-07.18 — N calls with same nonce → 1 row."""
    conn = connect()
    try:
        _seed_user_session_message(conn)
    finally:
        conn.close()
    nonce = "test-nonce-100x"
    args = {
        "nonce": nonce,
        "planner_run_id": "m1",
        "thread_id": "s1:m1",
        "step_id": "s1",
        "chat_session_id": "s1",
        "user_id": "u1",
        "argv": ["gmail", "users", "messages", "send", "--to", "x@y.com"],
        "preview": {"to": "x@y.com", "body": "hi"},
        "risk_class": "mutation",
        "created_from_node": "execute_step",
    }
    for _ in range(100):
        get_or_create_confirmation_for_planner_step(**args)
    conn = connect()
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM confirmations WHERE planner_confirmation_nonce = ?",
            (nonce,),
        ).fetchone()[0]
    finally:
        conn.close()
    assert count == 1, f"expected exactly 1 confirmation row, got {count}"


def test_get_or_create_returns_same_id_on_replay(temp_db: Path) -> None:
    conn = connect()
    try:
        _seed_user_session_message(conn)
    finally:
        conn.close()
    args = {
        "nonce": "stable-nonce-1",
        "planner_run_id": "m1",
        "thread_id": "s1:m1",
        "step_id": "s1",
        "chat_session_id": "s1",
        "user_id": "u1",
        "argv": ["gmail", "users", "messages", "send"],
        "preview": {"to": "a@b.c"},
        "risk_class": "mutation",
        "created_from_node": "execute_step",
    }
    first = get_or_create_confirmation_for_planner_step(**args)
    second = get_or_create_confirmation_for_planner_step(**args)
    assert first["id"] == second["id"]
    assert first["planner_confirmation_nonce"] == "stable-nonce-1"
    # Metadata is preserved on first insert
    md = json.loads(second["metadata_json"])
    assert md["planner_run_id"] == "m1"
    assert md["step_id"] == "s1"


def test_get_or_create_reraises_non_nonce_integrity_errors(temp_db: Path) -> None:
    """Only the expected unique-nonce replay race is swallowed."""
    with pytest.raises(sqlite3.IntegrityError):
        get_or_create_confirmation_for_planner_step(
            nonce="not-a-race",
            planner_run_id="missing-message",
            thread_id="missing-session:missing-message",
            step_id="s1",
            chat_session_id="missing-session",
            user_id="missing-user",
            argv=["gmail", "users", "messages", "send"],
            preview={"to": "a@b.c"},
            risk_class="mutation",
            created_from_node="execute_step",
        )
