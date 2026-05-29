"""End-to-end tests for the structured_blocks transport (R2 / PR-2 #13).

HALLUCINATION_MITIGATION_PLAN.md §5 R2 + §14 PR-2 #13. Validated
`present_table` blocks must arrive on `TurnResult.metadata['structured_blocks']`
so the frontend can render them deterministically and R6 telemetry can
count their numeric tokens.

The tests exercise:
- The collector helper directly.
- The full _handle_llm_turn loop where the LLM calls present_table and
  the validated block ends up on TurnResult.metadata.
- Failed present_table calls do NOT contribute to structured_blocks.
"""

from __future__ import annotations



from backend.chat_engine import (
    ToolExecution,
    _handle_llm_turn,
    collect_structured_blocks,
)
from backend.llm.providers import LLMFunctionCallRequest, LLMResponse


# -- Collector helper ---------------------------------------------------------


def test_collect_structured_blocks_empty_list():
    assert collect_structured_blocks([]) == []


def test_collect_structured_blocks_filters_non_present_table():
    other = ToolExecution(tool="gws_exec", argv=["x"], result_json={"foo": 1}, exit_code=0, duration_ms=1)
    pt_block = {"title": "x", "columns": [], "rows": [], "notes": None, "source_tool_call_ids": []}
    pt = ToolExecution(tool="present_table", argv=[], result_json=pt_block, exit_code=0, duration_ms=0)
    assert collect_structured_blocks([other, pt]) == [pt_block]


def test_collect_structured_blocks_skips_failed_present_table():
    bad = ToolExecution(
        tool="present_table",
        argv=[],
        result_json={"error": "value mismatch"},
        exit_code=2,
        duration_ms=0,
    )
    assert collect_structured_blocks([bad]) == []


def test_collect_structured_blocks_preserves_order():
    pt1 = {"title": "first"}
    pt2 = {"title": "second"}
    calls = [
        ToolExecution(tool="present_table", argv=[], result_json=pt1, exit_code=0, duration_ms=0),
        ToolExecution(tool="gws_exec", argv=["x"], result_json={}, exit_code=0, duration_ms=1),
        ToolExecution(tool="present_table", argv=[], result_json=pt2, exit_code=0, duration_ms=0),
    ]
    blocks = collect_structured_blocks(calls)
    assert [b["title"] for b in blocks] == ["first", "second"]


# -- End-to-end through _handle_llm_turn --------------------------------------


class _FakeProvider:
    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.call_count = 0

    def generate_content(self, *, contents, system_instruction, function_declarations, sampling=None):
        if self.call_count >= len(self._responses):
            raise AssertionError(f"FakeProvider exhausted after {self.call_count} calls")
        r = self._responses[self.call_count]
        self.call_count += 1
        return r

    def generate_structured(self, **_):  # pragma: no cover
        raise NotImplementedError


def test_present_table_end_to_end_block_on_metadata(monkeypatch):
    """Two-pass turn: (1) gws_compose for the data, (2) present_table
    citing it. The validated block must end up on
    TurnResult.metadata['structured_blocks']."""
    import backend.chat_engine as ce

    # First LLM response: call gws_compose to fetch data.
    compose_call = LLMResponse(
        text="",
        function_calls=[
            LLMFunctionCallRequest(
                id="fc-compose",
                name="gws_compose",
                args={"argv": ["classroom", "grade_summary", "--course", "c1"]},
            ),
        ],
    )
    # Second LLM response: call present_table citing the compose result.
    present_call = LLMResponse(
        text="",
        function_calls=[
            LLMFunctionCallRequest(
                id="fc-present",
                name="present_table",
                args={
                    "title": "GRS marks",
                    "columns": [
                        {"key": "title", "label": "Assignment"},
                        {"key": "grade", "label": "Grade"},
                    ],
                    "rows": [
                        {"cells": {
                            # Cite the compose call's function_call.id ("fc-compose").
                            # The gws_compose stub deliberately returns a DIFFERENT
                            # ToolExecution.id ("server-uuid-xyz"); this passes ONLY
                            # because the loop reconciles ToolExecution.id with the
                            # model's function_call.id (review round 8).
                            "title": {"value": "PA01", "source": {"tool_call_id": "fc-compose", "json_path": "$.coursework[0].title"}},
                            "grade": {"value": 30, "source": {"tool_call_id": "fc-compose", "json_path": "$.coursework[0].mySubmission.assignedGrade"}},
                        }},
                    ],
                },
            ),
        ],
    )
    # Third: final text.
    final_text = LLMResponse(text="Here is your GRS grade.", function_calls=[])

    fake = _FakeProvider([compose_call, present_call, final_text])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: fake)

    # Stub gws_compose to return a known classroom payload with a stable id.
    grade_payload = {
        "course": {"id": "c1", "name": "GRS"},
        "coursework": [
            {"id": "cw1", "title": "PA01", "maxPoints": 31,
             "mySubmission": {"assignedGrade": 30, "state": "RETURNED"}},
        ],
    }

    def _fake_gws_compose(argv, user_id):
        # Returns a DIFFERENT id than the model's function_call.id to prove
        # the loop's id reconciliation is what makes the citation resolve.
        return ToolExecution(
            tool="gws_compose",
            argv=argv,
            result_json=grade_payload,
            exit_code=0,
            duration_ms=1,
            id="server-uuid-xyz",
        )

    monkeypatch.setattr(ce, "gws_compose", _fake_gws_compose)

    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[], conversation_history=[{"role": "user", "content": "marks?"}],
    )

    assert result.assistant_content == "Here is your GRS grade."
    assert result.metadata is not None
    blocks = result.metadata.get("structured_blocks")
    assert isinstance(blocks, list) and len(blocks) == 1
    block = blocks[0]
    assert block["title"] == "GRS marks"
    assert block["rows"][0]["cells"]["grade"]["value"] == 30
    # The provenance id is the reconciled function_call.id, not the stub's.
    assert block["source_tool_call_ids"] == ["fc-compose"]


def test_present_table_validation_failure_is_not_in_structured_blocks(monkeypatch):
    """A failed present_table call (cell value doesn't match source)
    surfaces a tool_error to the LLM but must NOT contribute to
    structured_blocks. The LLM can retry; only the successful validated
    block (if any) appears in metadata."""
    import backend.chat_engine as ce

    compose_call = LLMResponse(
        text="",
        function_calls=[LLMFunctionCallRequest(
            id="fc-compose",
            name="gws_compose",
            args={"argv": ["classroom", "grade_summary", "--course", "c1"]},
        )],
    )
    # First present_table attempt: WRONG value (25 vs source 30) → validator rejects.
    bad_present = LLMResponse(
        text="",
        function_calls=[LLMFunctionCallRequest(
            id="fc-bad",
            name="present_table",
            args={
                "title": "Wrong",
                "columns": [{"key": "g", "label": "G"}],
                "rows": [{"cells": {"g": {"value": 25, "source": {"tool_call_id": "fc-compose", "json_path": "$.coursework[0].mySubmission.assignedGrade"}}}}],
            },
        )],
    )
    # Second attempt: correct.
    good_present = LLMResponse(
        text="",
        function_calls=[LLMFunctionCallRequest(
            id="fc-good",
            name="present_table",
            args={
                "title": "Correct",
                "columns": [{"key": "g", "label": "G"}],
                "rows": [{"cells": {"g": {"value": 30, "source": {"tool_call_id": "fc-compose", "json_path": "$.coursework[0].mySubmission.assignedGrade"}}}}],
            },
        )],
    )
    final_text = LLMResponse(text="Done.", function_calls=[])

    fake = _FakeProvider([compose_call, bad_present, good_present, final_text])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: fake)

    grade_payload = {
        "coursework": [{"mySubmission": {"assignedGrade": 30}}],
    }

    def _fake_gws_compose(argv, user_id):
        return ToolExecution(
            tool="gws_compose", argv=argv, result_json=grade_payload,
            exit_code=0, duration_ms=1, id="tc-compose-1",
        )

    monkeypatch.setattr(ce, "gws_compose", _fake_gws_compose)

    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[], conversation_history=[{"role": "user", "content": "marks?"}],
    )

    # Only the good block appears in structured_blocks; the bad attempt
    # (exit_code != 0) was filtered out by collect_structured_blocks.
    blocks = result.metadata["structured_blocks"]
    assert len(blocks) == 1
    assert blocks[0]["title"] == "Correct"
    assert blocks[0]["rows"][0]["cells"]["g"]["value"] == 30


def test_no_present_table_means_no_structured_blocks_key(monkeypatch):
    """A turn that calls gws_exec but never present_table must leave
    metadata['structured_blocks'] absent — we don't want to pollute
    every assistant message with an empty list."""
    import backend.chat_engine as ce

    fake = _FakeProvider([LLMResponse(text="No tables here.", function_calls=[])])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: fake)

    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[], conversation_history=[{"role": "user", "content": "hi"}],
    )
    assert result.assistant_content == "No tables here."
    # No tool calls of any kind → no structured_blocks → metadata stays None.
    assert result.metadata is None
