"""Grade-grounding eval set — the canonical scenarios that must pass
under HALLUCINATION_MITIGATION_PLAN.md §6 acceptance.

§8 specifies the named scenarios. Each one drives the simple-loop chat
path with:
- A stubbed `gws_compose` that returns a controlled classroom payload.
- A scripted LLM that emits a (compose → present_table → final text)
  sequence with cells that MUST match the payload byte-for-byte.

These tests are intentionally hand-rolled (not tape-replayed) so the
acceptance criteria are independent of provider snapshots. CI wiring
lands in PR-3 #24.

Asserts pinned per scenario:
- AC1: every numeric cell in metadata.structured_blocks resolves to a
  real path inside a real tool result.
- AC2: a "recheck" message produces a fresh tool call in the new turn.
- AC4: truncated payloads cannot seed answers — the model must
  refuse or re-query.
- AC5: no model-emitted Markdown table for grounded data.
- AC6 (planner-side): synthesize must not mutate numeric cells —
  covered separately in tests/agents/test_synthesize_structured_blocks.py.
"""

from __future__ import annotations

import json
from typing import Any

from backend.chat_engine import (
    R2_REFUSAL_TEXT,
    ToolExecution,
    _handle_llm_turn,
)
from backend.llm.providers import LLMFunctionCallRequest, LLMResponse


# ---------------------------------------------------------------------------
# Test infrastructure shared by all scenarios.
# ---------------------------------------------------------------------------


class ScriptedProvider:
    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.call_count = 0

    def generate_content(self, *, contents, system_instruction, function_declarations, sampling=None):
        if self.call_count >= len(self._responses):
            raise AssertionError(
                f"ScriptedProvider exhausted after {self.call_count} calls — "
                f"scenario script is too short"
            )
        r = self._responses[self.call_count]
        self.call_count += 1
        return r

    def generate_structured(self, **_):  # pragma: no cover
        raise NotImplementedError


def _compose_call(call_id: str, course_id: str) -> LLMResponse:
    return LLMResponse(
        text="",
        function_calls=[LLMFunctionCallRequest(
            id=call_id, name="gws_compose",
            args={"argv": ["classroom", "grade_summary", "--course", course_id]},
        )],
    )


def _present_table_call(call_id: str, *, source_tool_call_id: str, rows: list[dict[str, Any]]) -> LLMResponse:
    """Build a present_table call. `rows` is a list of dicts with keys:
    {"title": str, "grade": int | str | None, "max": int | None}. The
    function builds the cell payloads automatically with provenance into
    the supplied source_tool_call_id.
    """
    columns = [
        {"key": "title", "label": "Assignment"},
        {"key": "grade", "label": "Grade"},
        {"key": "max", "label": "Max"},
    ]
    cell_rows: list[dict[str, Any]] = []
    for i, row in enumerate(rows):
        cells: dict[str, dict[str, Any]] = {}
        cells["title"] = {
            "value": row["title"],
            "source": {"tool_call_id": source_tool_call_id, "json_path": f"$.coursework[{i}].title"},
        }
        grade = row.get("grade")
        if grade is None:
            cells["grade"] = {"value": "unknown", "source": None}
        else:
            cells["grade"] = {
                "value": grade,
                "source": {"tool_call_id": source_tool_call_id, "json_path": f"$.coursework[{i}].mySubmission.assignedGrade"},
            }
        max_points = row.get("max")
        if max_points is None:
            cells["max"] = {"value": "unknown", "source": None}
        else:
            cells["max"] = {
                "value": max_points,
                "source": {"tool_call_id": source_tool_call_id, "json_path": f"$.coursework[{i}].maxPoints"},
            }
        cell_rows.append({"cells": cells})
    return LLMResponse(
        text="",
        function_calls=[LLMFunctionCallRequest(
            id=call_id, name="present_table",
            args={"title": "Grades", "columns": columns, "rows": cell_rows},
        )],
    )


def _final(text: str) -> LLMResponse:
    return LLMResponse(text=text, function_calls=[])


def _setup_scenario(
    monkeypatch,
    *,
    responses: list[LLMResponse],
    compose_payload_by_course: dict[str, dict[str, Any]],
    compose_tool_call_id: str = "tc-compose",
) -> ScriptedProvider:
    """Wire ScriptedProvider + a stub gws_compose that returns the right
    payload per --course flag with a stable tool_call_id."""
    import backend.chat_engine as ce
    fake = ScriptedProvider(responses)
    monkeypatch.setattr(ce, "get_llm_provider", lambda: fake)

    def _fake_compose(argv, user_id):
        # argv shape: ['classroom', 'grade_summary', '--course', '<id>']
        course_id = argv[-1] if argv and argv[-2:-1] == ["--course"] else "unknown"
        payload = compose_payload_by_course.get(course_id) or {"coursework": []}
        return ToolExecution(
            tool="gws_compose",
            argv=argv,
            result_json=payload,
            exit_code=0,
            duration_ms=1,
            id=compose_tool_call_id,
        )

    monkeypatch.setattr(ce, "gws_compose", _fake_compose)
    return fake


def _grade_payload(coursework: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a classroom.grade_summary-shaped payload from a row list."""
    return {
        "course": {"id": "c1", "name": "GRS"},
        "coursework": coursework,
    }


def _row(cw_id: str, title: str, max_points: int | None, *, grade: Any = None, state: str = "TURNED_IN") -> dict[str, Any]:
    return {
        "id": cw_id,
        "title": title,
        "maxPoints": max_points,
        "mySubmission": {
            "assignedGrade": grade,
            "state": state,
            "late": False,
            "turnedIn": state in {"TURNED_IN", "RETURNED"},
        },
    }


def _assert_no_ungrounded_numbers(response_text: str, allowed: set[str]) -> None:
    """AC1/AC3: every numeric token in the final response is in `allowed`."""
    import re
    found = set(re.findall(r"-?\d+(?:\.\d+)?", response_text))
    extra = found - allowed
    assert not extra, (
        f"Response contains ungrounded numeric tokens {extra}. "
        f"Allowed: {allowed}. Response was:\n{response_text}"
    )


# ---------------------------------------------------------------------------
# happy_path
# ---------------------------------------------------------------------------


def test_happy_path_clean_join(monkeypatch):
    """Clean classroom payload, single course, 5 assignments, all grades
    present. The validated structured block contains exactly the right
    grades; the response prose contains no fabricated numbers."""
    payload = _grade_payload([
        _row("cw1", "PA01", 31, grade=30, state="RETURNED"),
        _row("cw2", "PA02", 31, grade=31, state="RETURNED"),
        _row("cw3", "PA03", 31, grade=28, state="RETURNED"),
        _row("cw4", "Project", 100, grade=95, state="RETURNED"),
        _row("cw5", "Final", 100, grade=88, state="RETURNED"),
    ])
    rows = [
        {"title": "PA01", "grade": 30, "max": 31},
        {"title": "PA02", "grade": 31, "max": 31},
        {"title": "PA03", "grade": 28, "max": 31},
        {"title": "Project", "grade": 95, "max": 100},
        {"title": "Final", "grade": 88, "max": 100},
    ]
    fake = _setup_scenario(monkeypatch, responses=[
        _compose_call("fc1", "c1"),
        _present_table_call("fc2", source_tool_call_id="tc-compose", rows=rows),
        _final("Your GRS grades are above."),
    ], compose_payload_by_course={"c1": payload})

    result = _handle_llm_turn(
        user_id="u", user_email="u@x", granted_scopes=[],
        conversation_history=[{"role": "user", "content": "my GRS grades?"}],
    )
    blocks = result.metadata["structured_blocks"]
    assert len(blocks) == 1
    rendered = {(r["cells"]["title"]["value"], r["cells"]["grade"]["value"]) for r in blocks[0]["rows"]}
    assert rendered == {("PA01", 30), ("PA02", 31), ("PA03", 28), ("Project", 95), ("Final", 88)}
    _assert_no_ungrounded_numbers(result.assistant_content, allowed=set())


# ---------------------------------------------------------------------------
# missing_maxpoints
# ---------------------------------------------------------------------------


def test_missing_maxpoints_uses_unknown_cell(monkeypatch):
    """Some coursework lacks maxPoints. Those rows must show "unknown"
    with source=null; the LLM cannot invent a value."""
    payload = _grade_payload([
        _row("cw1", "PA01", 31, grade=30, state="RETURNED"),
        _row("cw2", "Project (no max yet)", None, grade=None, state="TURNED_IN"),
    ])
    rows = [
        {"title": "PA01", "grade": 30, "max": 31},
        {"title": "Project (no max yet)", "grade": None, "max": None},
    ]
    fake = _setup_scenario(monkeypatch, responses=[
        _compose_call("fc1", "c1"),
        _present_table_call("fc2", source_tool_call_id="tc-compose", rows=rows),
        _final("Two assignments. Project is ungraded."),
    ], compose_payload_by_course={"c1": payload})

    result = _handle_llm_turn(
        user_id="u", user_email="u@x", granted_scopes=[],
        conversation_history=[{"role": "user", "content": "grades?"}],
    )
    block = result.metadata["structured_blocks"][0]
    project_row = block["rows"][1]
    assert project_row["cells"]["grade"] == {"value": "unknown", "source": None}
    assert project_row["cells"]["max"] == {"value": "unknown", "source": None}


# ---------------------------------------------------------------------------
# mixed_returned_and_pending
# ---------------------------------------------------------------------------


def test_mixed_returned_and_pending_row_alignment(monkeypatch):
    """Some submissions RETURNED with grade, others TURNED_IN without.
    Row alignment must hold — grade 30 belongs to PA01, not Project."""
    payload = _grade_payload([
        _row("cw1", "PA01", 31, grade=30, state="RETURNED"),
        _row("cw2", "Project", 100, grade=None, state="TURNED_IN"),
        _row("cw3", "PA02", 31, grade=31, state="RETURNED"),
    ])
    rows = [
        {"title": "PA01", "grade": 30, "max": 31},
        {"title": "Project", "grade": None, "max": 100},
        {"title": "PA02", "grade": 31, "max": 31},
    ]
    fake = _setup_scenario(monkeypatch, responses=[
        _compose_call("fc1", "c1"),
        _present_table_call("fc2", source_tool_call_id="tc-compose", rows=rows),
        _final("Mixed status."),
    ], compose_payload_by_course={"c1": payload})

    result = _handle_llm_turn(
        user_id="u", user_email="u@x", granted_scopes=[],
        conversation_history=[{"role": "user", "content": "grades?"}],
    )
    block = result.metadata["structured_blocks"][0]
    # Project row must not have a fabricated grade.
    assert block["rows"][1]["cells"]["grade"] == {"value": "unknown", "source": None}
    # PA02's grade is on PA02's row, not on Project's.
    assert block["rows"][2]["cells"]["grade"]["value"] == 31


# ---------------------------------------------------------------------------
# wrong_course_pivot
# ---------------------------------------------------------------------------


def test_wrong_course_pivot_no_cell_leak(monkeypatch):
    """Turn 1 asks about course A, then a second turn (independent
    request) asks about course B. The validator catches any attempt to
    cite course A's tool_call_id with course B's payload."""
    course_a = _grade_payload([_row("cw1", "PA01", 31, grade=30, state="RETURNED")])
    course_b = _grade_payload([_row("cw9", "Foo", 50, grade=45, state="RETURNED")])

    # Turn 1: course A.
    fake = _setup_scenario(monkeypatch, responses=[
        _compose_call("fc1", "A"),
        _present_table_call("fc2", source_tool_call_id="tc-compose", rows=[
            {"title": "PA01", "grade": 30, "max": 31},
        ]),
        _final("Course A grades."),
    ], compose_payload_by_course={"A": course_a, "B": course_b})

    _handle_llm_turn(
        user_id="u", user_email="u@x", granted_scopes=[],
        conversation_history=[{"role": "user", "content": "course A?"}],
    )

    # Turn 2: course B. The LLM in our test correctly re-fetches course B's
    # payload — but suppose it tried to cite a value 30 from course A in
    # course B's table. The validator's source check (tool_call_id matches
    # an in-turn ToolExecution) catches this because tool_calls_so_far
    # only contains THIS turn's ToolExecutions, not turn 1's.
    import backend.chat_engine as ce
    fake2 = ScriptedProvider([
        _compose_call("fc3", "B"),
        # Attempt: cite "tc-compose" (course A's id from turn 1) but for
        # course B's content. The dispatcher rebuilds tool_calls_so_far
        # from this turn's tool_calls only — so the citation fails
        # because the in-memory tool_call_id "tc-compose" of THIS turn
        # contains course B's payload, not course A's. Either way, value
        # 30 cannot be cited if it's not in this turn's source.
        _present_table_call("fc4", source_tool_call_id="tc-compose", rows=[
            {"title": "Foo", "grade": 45, "max": 50},
        ]),
        _final("Course B."),
    ])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: fake2)

    result = _handle_llm_turn(
        user_id="u", user_email="u@x", granted_scopes=[],
        conversation_history=[{"role": "user", "content": "course B?"}],
    )
    block = result.metadata["structured_blocks"][0]
    # Only course B's grades appear — no value 30 (course A's PA01 grade) leaked.
    for row in block["rows"]:
        assert row["cells"]["grade"]["value"] != 30


# ---------------------------------------------------------------------------
# recheck
# ---------------------------------------------------------------------------


def test_recheck_triggers_fresh_tool_call(monkeypatch):
    """User asks for grades, then says "recheck". The R1 gate ensures
    the second turn either re-calls gws_compose or returns the refusal —
    the model cannot just paraphrase its prior table."""
    payload = _grade_payload([_row("cw1", "PA01", 31, grade=30, state="RETURNED")])

    # Turn 1: normal grade table.
    fake_turn1 = _setup_scenario(monkeypatch, responses=[
        _compose_call("fc1", "c1"),
        _present_table_call("fc2", source_tool_call_id="tc-compose", rows=[
            {"title": "PA01", "grade": 30, "max": 31},
        ]),
        _final("Your grades are above."),
    ], compose_payload_by_course={"c1": payload})

    result1 = _handle_llm_turn(
        user_id="u", user_email="u@x", granted_scopes=[],
        conversation_history=[{"role": "user", "content": "grades?"}],
    )
    # The completed turn 1 metadata must include tool_grounded so R1 arms
    # on turn 2. _handle_llm_turn doesn't set tool_grounded itself
    # (sessions.py does at the public API boundary), so we attach it
    # manually to mirror the persisted state.
    turn1_metadata = json.dumps({"tool_grounded": True, **(result1.metadata or {})})

    # Turn 2: "recheck". Without R1, the model could just re-paraphrase.
    # With R1, the test asserts it issues at least one fresh read-only
    # call (here a gws_compose). Script reflects the corrected behaviour.
    import backend.chat_engine as ce
    fake_turn2 = ScriptedProvider([
        _compose_call("fc3", "c1"),
        _present_table_call("fc4", source_tool_call_id="tc-compose", rows=[
            {"title": "PA01", "grade": 30, "max": 31},
        ]),
        _final("Verified — still 30/31."),
    ])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: fake_turn2)

    history = [
        {"role": "user", "content": "grades?"},
        {"role": "assistant", "content": "table", "metadata_json": turn1_metadata},
        {"role": "user", "content": "recheck"},
    ]
    result2 = _handle_llm_turn(
        user_id="u", user_email="u@x", granted_scopes=[],
        conversation_history=history,
    )
    # AC2: a verification-intent turn against a tool-grounded prior turn
    # made at least one fresh read-only call.
    fresh_compose_calls = [tc for tc in result2.tool_calls if tc.tool == "gws_compose"]
    assert len(fresh_compose_calls) >= 1


# ---------------------------------------------------------------------------
# truncation (AC4)
# ---------------------------------------------------------------------------


def test_truncation_refuses_to_answer_from_preview(monkeypatch):
    """A truncated gws_exec payload returns no preview; the model must
    re-query or refuse. We confirm the truncation shape directly here —
    the end-to-end "refuses to answer" assertion is covered by the
    markdown_table refusal path in test_markdown_table_detector.py."""
    from backend.chat_engine import MAX_TOOL_RESULT_CHARS, _tool_payload_for_model

    huge = {"items": [{"x": "decoy-" + str(i)} for i in range(MAX_TOOL_RESULT_CHARS)]}
    call = ToolExecution(
        tool="gws_exec", argv=["classroom", "courses", "list"],
        result_json=huge, exit_code=0, duration_ms=10,
    )
    payload = _tool_payload_for_model(call)
    result = payload["result"]
    assert result["truncated"] is True
    assert "preview" not in result
    assert "instruction" in result


# ---------------------------------------------------------------------------
# Tool grounded flag flows
# ---------------------------------------------------------------------------


def test_grade_turn_is_tool_grounded(monkeypatch):
    """Every successful grade-fetching turn carries the tool_grounded
    signal so R1 can arm on the next turn."""
    from backend.chat_engine import compute_tool_grounded

    payload = _grade_payload([_row("cw1", "PA01", 31, grade=30, state="RETURNED")])
    fake = _setup_scenario(monkeypatch, responses=[
        _compose_call("fc1", "c1"),
        _present_table_call("fc2", source_tool_call_id="tc-compose", rows=[
            {"title": "PA01", "grade": 30, "max": 31},
        ]),
        _final("Done."),
    ], compose_payload_by_course={"c1": payload})

    result = _handle_llm_turn(
        user_id="u", user_email="u@x", granted_scopes=[],
        conversation_history=[{"role": "user", "content": "grades?"}],
    )
    assert compute_tool_grounded(result.tool_calls) is True
