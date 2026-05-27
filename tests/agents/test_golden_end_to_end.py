"""End-to-end golden tests for the M3 planner.

Phase 7 M3.5. Drives the full graph (decompose → plan → execute_step
→ check_progress → synthesize → END) with scripted provider outputs
and mocked sub-turn delegation. Asserts plan SHAPE + tool argv summary
+ final response substring per PHASE_7_PLAN_V3 Appendix A.

Categories covered:
- Category 1 (multi-service search & synthesis): 'Find everything from
  conversations with Priya'.
- Category 2 (long-horizon planning): 'Help me prepare for exams'.
- Category 5 (compositional commands): 'Create a Doc with the summary
  and share it with my advisor'.

The tests use a _ScriptedProvider that returns canned structured outputs
in order: one for decompose, one for plan, one per check_progress call,
and one for synthesize. Sub-turn delegation (_run_existing_turn_path) is
patched to return canned TurnResults per step.
"""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

import backend.agents.planner as planner_module
import backend.agents.planner_graph as planner_graph_module
import backend.chat_engine as chat_engine_module
from backend.agents.planner_graph import (
    DecomposeAmbiguity,
    DecomposeIntent,
    DecomposeOutput,
    PlanOutput,
    PlanStepOutput,
    ProgressDecisionOutput,
    SynthesizeOutput,
)
from backend.agents.saver import _reset_for_tests as reset_saver
from backend.agents.saver import setup_saver
from backend.chat_engine import TurnResult, ToolExecution
from backend.config.config import get_settings
from backend.persistence.db import connect, initialize_database
from backend.persistence.planner_runs import get_planner_run


@pytest.fixture
def temp_db_and_saver(monkeypatch: pytest.MonkeyPatch):
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "golden.db"
    get_settings.cache_clear()
    settings = get_settings()
    monkeypatch.setattr(settings, "database_path", db_path, raising=True)
    initialize_database()
    reset_saver()
    setup_saver()
    planner_module._reset_for_tests()
    yield settings
    planner_module._reset_for_tests()
    reset_saver()
    get_settings.cache_clear()


def _seed_user_session_message(message_id: str = "msg_golden") -> tuple[str, str, str]:
    conn = connect()
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO users (id, google_sub, email, name, picture_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("u_g", "sub_g", "u_g@x.x", "U", None, now),
        )
        conn.execute(
            "INSERT INTO chat_sessions (id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("sess_g", "u_g", "T", now, now),
        )
        conn.execute(
            "INSERT INTO messages (id, chat_session_id, role, content, ts) "
            "VALUES (?, ?, ?, ?, ?)",
            (message_id, "sess_g", "user", "test", now),
        )
        conn.commit()
    finally:
        conn.close()
    return "u_g", "sess_g", message_id


class _ScriptedProvider:
    """Returns scripted structured-output responses in order.

    Each entry is a BaseModel instance matching the schema of the
    expected next call.
    """

    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.call_history: list[tuple[str, dict]] = []

    def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
        self.call_history.append((schema.__name__, {"contents": contents}))
        if not self.script:
            raise RuntimeError(f"script exhausted; got call for {schema.__name__}")
        next_response = self.script.pop(0)
        # Sanity: assert the canned response matches the requested schema
        assert isinstance(next_response, schema), (
            f"scripted response was {type(next_response).__name__} but caller "
            f"requested {schema.__name__}"
        )
        return next_response

    def generate_content(self, **kwargs):  # pragma: no cover
        raise NotImplementedError


def _make_step_turn(content: str, tools: list[str] | None = None) -> TurnResult:
    return TurnResult(
        assistant_content=content,
        tool_calls=[
            ToolExecution(tool=name, argv=[name], result_json={}, exit_code=0, duration_ms=1)
            for name in (tools or [])
        ],
    )


def _patch_sub_turn(monkeypatch: pytest.MonkeyPatch, scripted_results: list[TurnResult]) -> list[str]:
    """Patch _run_existing_turn_path to return canned per-step results.
    Returns a list that will record each sub_prompt called."""
    pending = list(scripted_results)
    recorded_prompts: list[str] = []

    def stub(**kwargs):
        recorded_prompts.append(kwargs["user_message"])
        if not pending:
            raise RuntimeError("sub-turn script exhausted")
        return pending.pop(0)

    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", stub)
    return recorded_prompts


# ---------------------------------------------------------------------------
# Category 1 — Multi-service search & synthesis
# ---------------------------------------------------------------------------


def test_priya_multi_service_search_end_to_end(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Find everything from conversations with Priya about the conference."""
    user_id, session_id, msg_id = _seed_user_session_message()

    provider = _ScriptedProvider([
        # decompose
        DecomposeOutput(
            bypass=False, confidence=0.92,
            reason="multi-service search across Gmail/Calendar/Drive/Chat",
            intent_inventory=[
                DecomposeIntent(intent_id="i1", intent_type="multi_service_search",
                                confidence=0.92, description="find Priya + conference content"),
            ],
        ),
        # plan
        PlanOutput(steps=[
            PlanStepOutput(step_id="s1", description="Gmail search",
                           sub_prompt="search Gmail for messages from Priya mentioning conference"),
            PlanStepOutput(step_id="s2", description="Calendar search",
                           sub_prompt="find calendar events with Priya about conference"),
            PlanStepOutput(step_id="s3", description="Drive search",
                           sub_prompt="find Drive files mentioning Priya + conference"),
        ]),
        # check_progress after s1
        ProgressDecisionOutput(next_action="continue", reason="2 more steps remain"),
        # check_progress after s2
        ProgressDecisionOutput(next_action="continue", reason="1 more step remains"),
        # check_progress after s3 auto-synthesizes (current_step_index >= len(plan))
        # — no LLM call, so no script entry needed here.
        # synthesize
        SynthesizeOutput(response_prose=(
            "Found 3 sources mentioning Priya and the conference:\n"
            "- 5 Gmail threads\n- 2 Calendar events next week\n"
            "- 1 Drive doc draft from last month."
        )),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    sub_prompts = _patch_sub_turn(monkeypatch, [
        _make_step_turn("5 Gmail threads found", tools=["gws_exec"]),
        _make_step_turn("2 calendar events found", tools=["gws_exec"]),
        _make_step_turn("1 drive file found", tools=["gws_exec"]),
    ])

    result = planner_module.process_turn(
        user_id=user_id, user_email="u@x.x", granted_scopes=[],
        session_id=session_id, user_message_id=msg_id,
        prompt="Find everything from my conversations with Priya about the conference",
        conversation_history=[],
    )

    # Final response includes synthesized narrative
    assert "Priya" in result.assistant_content or "Gmail" in result.assistant_content
    assert "3 sources" in result.assistant_content

    # Plan shape: 3 steps in order
    assert len(sub_prompts) == 3
    assert "Gmail" in sub_prompts[0]
    assert "Calendar" in sub_prompts[1] or "calendar" in sub_prompts[1]
    assert "Drive" in sub_prompts[2] or "drive" in sub_prompts[2]

    # planner_runs row is completed
    run = get_planner_run(msg_id)
    assert run is not None
    assert run["status"] == "completed"


# ---------------------------------------------------------------------------
# Category 2 — Long-horizon planning
# ---------------------------------------------------------------------------


def test_exam_prep_long_horizon_end_to_end(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, session_id, msg_id = _seed_user_session_message()

    provider = _ScriptedProvider([
        DecomposeOutput(
            bypass=False, confidence=0.91,
            reason="multi-step study plan",
            intent_inventory=[
                DecomposeIntent(intent_id="i1", intent_type="list_classroom_courses",
                                confidence=0.95, description="enumerate active courses"),
                DecomposeIntent(intent_id="i2", intent_type="list_coursework",
                                confidence=0.93, description="exam-flagged coursework"),
                DecomposeIntent(intent_id="i3", intent_type="long_horizon_plan",
                                confidence=0.85, description="propose study schedule"),
            ],
        ),
        PlanOutput(steps=[
            PlanStepOutput(step_id="s1", description="list courses",
                           sub_prompt="list my active classroom courses"),
            PlanStepOutput(step_id="s2", description="get coursework",
                           sub_prompt="for each course, list exam-related coursework due in 14d"),
            PlanStepOutput(step_id="s3", description="propose schedule",
                           sub_prompt="propose a study schedule given my calendar free time"),
        ]),
        ProgressDecisionOutput(next_action="continue", reason="need coursework"),
        ProgressDecisionOutput(next_action="continue", reason="need schedule"),
        # check_progress after s3 auto-synthesizes (end of plan; no LLM call)
        SynthesizeOutput(response_prose=(
            "Here is your study plan for next week:\n\n"
            "| Course | Exam Date | Hours | Suggested Slot |\n"
            "|---|---|---|---|\n"
            "| Research Methods | Mon | 4h | Sun 2-6pm |\n"
            "| Machine Learning | Wed | 5h | Tue 9am-2pm |"
        )),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    sub_prompts = _patch_sub_turn(monkeypatch, [
        _make_step_turn("Found 2 courses: Research Methods, Machine Learning"),
        _make_step_turn("Mon: Research Methods exam; Wed: ML exam"),
        _make_step_turn("Suggested: Sun afternoon + Tue morning"),
    ])

    result = planner_module.process_turn(
        user_id=user_id, user_email="u@x.x", granted_scopes=[],
        session_id=session_id, user_message_id=msg_id,
        prompt="Help me prepare for next week's exams",
        conversation_history=[],
    )

    assert "study plan" in result.assistant_content.lower()
    assert "Research Methods" in result.assistant_content
    assert "Machine Learning" in result.assistant_content
    assert len(sub_prompts) == 3


# ---------------------------------------------------------------------------
# Category 5 — Compositional command (gated mutation: create Doc + share)
# ---------------------------------------------------------------------------


def test_compositional_with_pending_confirmation_interrupts(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When a step produces pending_confirmation, the graph interrupts.
    M4.1: process_turn converts the interrupt into a TurnResult with
    metadata flags. M4.2 wires the resume endpoint.
    """

    user_id, session_id, msg_id = _seed_user_session_message()

    provider = _ScriptedProvider([
        DecomposeOutput(
            bypass=False, confidence=0.9,
            reason="compositional with mutation",
            intent_inventory=[DecomposeIntent(
                intent_id="i1", intent_type="create_doc_and_share",
                confidence=0.9, description="doc + share to advisor",
            )],
        ),
        PlanOutput(steps=[
            PlanStepOutput(step_id="s1", description="synthesize summary",
                           sub_prompt="produce summary of this week's research"),
            PlanStepOutput(step_id="s2", description="create doc",
                           sub_prompt="create a Google Doc with the summary"),
        ]),
        ProgressDecisionOutput(next_action="continue", reason="need to create doc"),
    ])
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    # Step 1: text result. Step 2: pending_confirmation triggers interrupt.
    pending_confirmation_payload = {
        "argv": ["docs", "documents", "create", "--title", "Research Summary"],
        "preview": {"kind": "docs.create", "title": "Research Summary"},
        "risk_class": "mutation",
    }
    _patch_sub_turn(monkeypatch, [
        _make_step_turn("Summary: progress on conference paper..."),
        TurnResult(
            assistant_content="prepared the doc for review",
            tool_calls=[],
            pending_confirmation=pending_confirmation_payload,
        ),
    ])

    # M4.1: process_turn no longer re-raises GraphInterrupt. It catches the
    # interrupt and returns a TurnResult with metadata flags so the API
    # layer can render the confirmation review UI normally.
    result = planner_module.process_turn(
        user_id=user_id, user_email="u@x.x", granted_scopes=[],
        session_id=session_id, user_message_id=msg_id,
        prompt="Create a Doc with the summary and share with my advisor",
        conversation_history=[],
    )
    metadata = result.metadata or {}
    assert metadata.get("_planner_pending_confirmation_id"), (
        "confirmation interrupt should populate _planner_pending_confirmation_id"
    )
    assert metadata.get("_planner_run_id") == msg_id

    # The confirmation row was created with planner metadata
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT * FROM confirmations WHERE planner_confirmation_nonce IS NOT NULL"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 1, f"expected 1 planner confirmation row, got {len(rows)}"
    confirmation = dict(rows[0])
    assert confirmation["risk_class"] == "mutation"
    import json as _json
    md = _json.loads(confirmation["metadata_json"])
    assert md["planner_run_id"] == msg_id
    assert md["step_id"] == "s2"
    assert md["created_from_node"] == "execute_step"


# ---------------------------------------------------------------------------
# Synthesize fallback to concatenation when no provider
# ---------------------------------------------------------------------------


def test_synthesize_no_provider_falls_back_to_concatenation(
    temp_db_and_saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When _get_planner_provider returns None at the synthesize call,
    the node concatenates step results as a fallback. End user gets
    the partial info rather than an error."""
    from backend.agents.planner_graph import synthesize, StepResult, PlanStep

    state = {
        "prompt": "x",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="", sub_prompt="")],
        "step_results": [
            StepResult(step_id="s1", final_text="hello from step 1"),
            StepResult(step_id="s2", final_text="hello from step 2"),
        ],
    }
    result = synthesize(state)  # type: ignore[arg-type]
    assert "hello from step 1" in result["final_response"]
    assert "hello from step 2" in result["final_response"]
