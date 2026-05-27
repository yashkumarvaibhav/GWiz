"""Tests for R4 — synthesize bypasses structured blocks.

HALLUCINATION_MITIGATION_PLAN.md §5 R4 + §14 PR-2 #17. The synthesize
node must never paraphrase numeric cells. Code splices validated blocks
into the final response based on the LLM-proposed order; cells stay
byte-identical across reruns (AC6).
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from backend.agents.planner_graph import (
    PlanStep,
    StepResult,
    StructuredBlockRef,
    SynthesizeOutput,
    SYNTHESIZE_SYSTEM_PROMPT,
    assemble_synthesized_response,
    synthesize,
)


def _block(*, title: str, grade: int) -> dict[str, Any]:
    return {
        "title": title,
        "columns": [{"key": "grade", "label": "Grade"}],
        "rows": [{"cells": {"grade": {"value": grade, "source": {"tool_call_id": "tc-x", "json_path": "$.x"}}}}],
        "notes": None,
        "source_tool_call_ids": ["tc-x"],
    }


# -- Assembly helper ----------------------------------------------------------


def test_assemble_orders_blocks_per_llm_proposal():
    block_a = _block(title="A", grade=30)
    block_b = _block(title="B", grade=31)
    blocks_by_step = {"s1": [block_a, block_b]}
    prose = "See {{block_s1_1}} then {{block_s1_0}}."
    order = [StructuredBlockRef(step_id="s1", index=1), StructuredBlockRef(step_id="s1", index=0)]

    assembled, ordered = assemble_synthesized_response(prose, order, blocks_by_step)

    assert ordered == [block_b, block_a]
    # Titles substituted in italics
    assert assembled == "See *B* then *A*."


def test_assemble_appends_unreferenced_blocks_at_end():
    """If the LLM doesn't reference a block in structured_block_order,
    code appends it at the end in produced order. AC6 contract."""
    block_a = _block(title="A", grade=30)
    block_b = _block(title="B", grade=31)
    blocks_by_step = {"s1": [block_a, block_b]}
    prose = "Only A: {{block_s1_0}}."
    order = [StructuredBlockRef(step_id="s1", index=0)]

    assembled, ordered = assemble_synthesized_response(prose, order, blocks_by_step)

    assert ordered == [block_a, block_b]  # B appended at end
    assert assembled == "Only A: *A*."


def test_assemble_drops_unknown_placeholders():
    """A placeholder for a non-existent block is dropped — code does not
    crash and does not invent content."""
    blocks_by_step = {"s1": [_block(title="real", grade=30)]}
    prose = "Real {{block_s1_0}} and fake {{block_s2_99}}."

    assembled, ordered = assemble_synthesized_response(prose, [], blocks_by_step)

    assert "*real*" in assembled
    # Fake placeholder substituted with empty string.
    assert "{{block_s2_99}}" not in assembled


def test_assemble_deduplicates_order():
    """Duplicate refs in structured_block_order produce one block in the
    final ordered list."""
    block_a = _block(title="A", grade=30)
    blocks_by_step = {"s1": [block_a]}
    order = [
        StructuredBlockRef(step_id="s1", index=0),
        StructuredBlockRef(step_id="s1", index=0),
    ]
    _, ordered = assemble_synthesized_response("text", order, blocks_by_step)
    assert ordered == [block_a]


def test_assemble_ignores_invalid_index_in_order():
    blocks_by_step = {"s1": [_block(title="A", grade=30)]}
    order = [
        StructuredBlockRef(step_id="s1", index=0),
        StructuredBlockRef(step_id="s1", index=99),
        StructuredBlockRef(step_id="s_missing", index=0),
    ]
    _, ordered = assemble_synthesized_response("text", order, blocks_by_step)
    assert len(ordered) == 1


def test_assemble_byte_identical_cells_across_reruns():
    """AC6: feeding the same structured_blocks input N times yields
    byte-identical numeric cells in the rendered output. Assembly is
    deterministic — no model in the loop here."""
    block = _block(title="GRS marks", grade=30)
    blocks_by_step = {"s1": [block]}
    order = [StructuredBlockRef(step_id="s1", index=0)]
    prose = "Your grade: {{block_s1_0}}."

    results = [
        assemble_synthesized_response(prose, order, blocks_by_step)
        for _ in range(5)
    ]
    # All five assembled outputs are byte-identical for prose AND blocks.
    first_prose, first_blocks = results[0]
    for prose_n, blocks_n in results[1:]:
        assert prose_n == first_prose
        assert blocks_n == first_blocks
    # Cell value 30 is unchanged.
    assert first_blocks[0]["rows"][0]["cells"]["grade"]["value"] == 30


# -- synthesize node integration ----------------------------------------------


class _FakeProvider:
    def __init__(self, structured_response: SynthesizeOutput | None = None, *, raise_on: bool = False):
        self.structured_response = structured_response
        self.raise_on = raise_on
        self.calls = 0

    def generate_content(self, **_):  # pragma: no cover
        raise NotImplementedError

    def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
        self.calls += 1
        if self.raise_on:
            raise RuntimeError("simulated provider failure")
        assert schema is SynthesizeOutput
        assert "STRUCTURED BLOCKS" in system_instruction
        return self.structured_response


@pytest.fixture
def fake_provider(monkeypatch):
    import backend.agents.planner_graph as pg

    def _setup(provider):
        monkeypatch.setattr(pg, "_get_planner_provider", lambda: provider)
        return provider

    return _setup


def test_synthesize_returns_assembled_prose_and_blocks(fake_provider):
    block = _block(title="GRS marks", grade=30)
    structured = SynthesizeOutput(
        response_prose="Your GRS table: {{block_s1_0}}",
        structured_block_order=[StructuredBlockRef(step_id="s1", index=0)],
    )
    fake_provider(_FakeProvider(structured))

    state = {
        "prompt": "marks?",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="grades", sub_prompt="get grades")],
        "step_results": [
            StepResult(step_id="s1", final_text="step text", structured_blocks=[block]),
        ],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    assert out["final_response"] == "Your GRS table: *GRS marks*"
    assert out["final_structured_blocks"] == [block]


def test_synthesize_falls_back_on_provider_failure(fake_provider):
    fake_provider(_FakeProvider(raise_on=True))
    block_a = _block(title="A", grade=30)
    block_b = _block(title="B", grade=31)

    state = {
        "prompt": "x",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="x", sub_prompt="x")],
        "step_results": [
            StepResult(step_id="s1", final_text="prose A", structured_blocks=[block_a]),
            StepResult(step_id="s2", final_text="prose B", structured_blocks=[block_b]),
        ],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    # Fallback concatenates step prose AND surfaces ALL blocks at the end
    # in produced order — no cells are paraphrased.
    assert "prose A" in out["final_response"]
    assert "prose B" in out["final_response"]
    assert out["final_structured_blocks"] == [block_a, block_b]


def test_synthesize_no_provider_concatenates_with_blocks(monkeypatch):
    """No provider configured → concatenate prose + all blocks at end."""
    import backend.agents.planner_graph as pg
    monkeypatch.setattr(pg, "_get_planner_provider", lambda: None)
    block = _block(title="A", grade=30)
    state = {
        "prompt": "x", "intent_inventory": [], "plan": [],
        "step_results": [
            StepResult(step_id="s1", final_text="hello", structured_blocks=[block]),
        ],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    assert out["final_response"] == "hello"
    assert out["final_structured_blocks"] == [block]


def test_synthesize_prompt_contains_blocks_summary_not_cell_values(fake_provider):
    """Codex amendment #4: synthesize must NOT see cell values. It sees
    (step_id, index, title) only. We assert this by inspecting the
    contents passed to generate_structured."""
    block = _block(title="GRS marks", grade=30)
    structured = SynthesizeOutput(response_prose="text", structured_block_order=[])
    provider = _FakeProvider(structured)
    fake_provider(provider)

    # Capture the contents arg.
    captured: dict[str, Any] = {}
    real = provider.generate_structured

    def _capture(*, schema, system_instruction, contents, sampling=None):
        captured["contents"] = contents
        return real(schema=schema, system_instruction=system_instruction, contents=contents, sampling=sampling)

    provider.generate_structured = _capture  # type: ignore[assignment]

    state = {
        "prompt": "marks?",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="grades", sub_prompt="get grades")],
        "step_results": [
            StepResult(step_id="s1", final_text="here is your data", structured_blocks=[block]),
        ],
    }
    synthesize(state)  # type: ignore[arg-type]

    flat_input = "\n".join(part.text for content in captured["contents"] for part in content.parts if part.text)
    assert "GRS marks" in flat_input
    assert "{{block_s1_0}}" in flat_input
    # The cell value 30 is NOT in the synthesis input — the LLM cannot
    # see it. The placeholder is the only handle.
    assert "30" not in flat_input


def test_synthesize_with_no_step_results_returns_safe_default(fake_provider):
    """No step_results → return a safe sentinel; do not call the provider."""
    provider = _FakeProvider(SynthesizeOutput(response_prose="should not be called", structured_block_order=[]))
    fake_provider(provider)
    out = synthesize({"step_results": []})  # type: ignore[arg-type]
    assert "wasn't able" in out["final_response"]
    assert out["final_structured_blocks"] == []
    assert provider.calls == 0


def test_synthesize_no_blocks_in_steps_returns_prose_only(fake_provider):
    """Step results with empty structured_blocks → synthesize is called,
    but the assembled response carries no blocks."""
    structured = SynthesizeOutput(response_prose="plain prose", structured_block_order=[])
    fake_provider(_FakeProvider(structured))
    state = {
        "prompt": "x", "intent_inventory": [], "plan": [],
        "step_results": [StepResult(step_id="s1", final_text="data")],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    assert out["final_response"] == "plain prose"
    assert out["final_structured_blocks"] == []
