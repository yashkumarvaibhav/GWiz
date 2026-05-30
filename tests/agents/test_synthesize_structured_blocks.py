"""Tests for R4 — synthesize bypasses structured blocks.

HALLUCINATION_MITIGATION_PLAN.md §5 R4 + §14 PR-2 #17. The synthesize
node must never paraphrase numeric cells. Code splices validated blocks
into the final response based on the LLM-proposed order; cells stay
byte-identical across reruns (AC6).
"""

from __future__ import annotations

from typing import Any

import pytest

from backend.agents.planner_graph import (
    PlanStep,
    StepResult,
    StructuredBlockRef,
    SynthesizeOutput,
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
    """On provider failure the fallback surfaces ALL blocks, and prose
    ONLY from steps that produced no block. A block-bearing step's
    final_text is redacted (round-5 Low fix): it could contain
    sub-turn prose numbers, and the main path keeps those out of the
    response too."""
    fake_provider(_FakeProvider(raise_on=True))
    block_a = _block(title="A", grade=30)

    state = {
        "prompt": "x",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="x", sub_prompt="x")],
        "step_results": [
            # Step with a block: prose redacted, block surfaced.
            StepResult(step_id="s1", final_text="the grade is 30 (raw prose)", structured_blocks=[block_a]),
            # Step without a block: prose surfaced.
            StepResult(step_id="s2", final_text="No matching events found.", structured_blocks=[]),
        ],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    # Block-bearing step's raw prose is NOT surfaced.
    assert "raw prose" not in out["final_response"]
    assert "30" not in out["final_response"]
    # Block-less step's prose IS surfaced.
    assert "No matching events found." in out["final_response"]
    # The validated block is surfaced.
    assert out["final_structured_blocks"] == [block_a]


def test_synthesize_no_provider_redacts_block_step_prose(monkeypatch):
    """No provider configured → fallback. A block-bearing step's prose is
    redacted; the block is surfaced under the safe table-fallback prose."""
    import backend.agents.planner_graph as pg
    monkeypatch.setattr(pg, "_get_planner_provider", lambda: None)
    block = _block(title="A", grade=30)
    state = {
        "prompt": "x", "intent_inventory": [], "plan": [],
        "step_results": [
            StepResult(step_id="s1", final_text="grade is 30", structured_blocks=[block]),
        ],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    # Raw "grade is 30" prose is redacted; the safe fallback prose is used.
    assert "30" not in out["final_response"]
    assert out["final_response"]  # non-empty
    assert out["final_structured_blocks"] == [block]


def test_synthesize_no_provider_surfaces_blockless_prose(monkeypatch):
    """No provider + a block-less step → that step's prose is surfaced
    verbatim (no block to redact behind)."""
    import backend.agents.planner_graph as pg
    monkeypatch.setattr(pg, "_get_planner_provider", lambda: None)
    state = {
        "prompt": "x", "intent_inventory": [], "plan": [],
        "step_results": [
            StepResult(step_id="s1", final_text="Drafted the email.", structured_blocks=[]),
        ],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    assert out["final_response"] == "Drafted the email."
    assert out["final_structured_blocks"] == []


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


# -- Review fix Block #2: markdown-table detector + final_text redaction ------


class _ScriptedProvider:
    """Provider that returns scripted responses in order. Lets us test the
    retry path where the first response has a Markdown table and the
    retry response does (or doesn't) clean it up."""

    def __init__(self, responses: list[SynthesizeOutput]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.system_instructions: list[str] = []

    def generate_content(self, **_):  # pragma: no cover
        raise NotImplementedError

    def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
        assert schema is SynthesizeOutput
        self.system_instructions.append(system_instruction)
        if self.calls >= len(self._responses):
            raise AssertionError(f"_ScriptedProvider exhausted after {self.calls} calls")
        out = self._responses[self.calls]
        self.calls += 1
        return out


def test_synthesize_retries_when_response_prose_has_markdown_table(fake_provider):
    """Reproduces Claude (review)'s attack: a fake synthesize provider
    returns a Markdown table with grade 999. Without the gate, the
    planner accepted it into final_response. With the gate, synthesize
    re-prompts with the no-tables override and the corrected response
    is used."""
    block = _block(title="GRS marks", grade=30)
    # First attempt: cheats with a Markdown table containing grade 999.
    bad = SynthesizeOutput(
        response_prose=(
            "Your grades:\n\n"
            "| Assignment | Grade |\n"
            "| --- | --- |\n"
            "| PA01 | 999 |\n"
        ),
        structured_block_order=[StructuredBlockRef(step_id="s1", index=0)],
    )
    # Retry: clean prose, references the block.
    good = SynthesizeOutput(
        response_prose="Your grades are in {{block_s1_0}}.",
        structured_block_order=[StructuredBlockRef(step_id="s1", index=0)],
    )
    scripted = _ScriptedProvider([bad, good])
    fake_provider(scripted)

    state = {
        "prompt": "marks?",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="grades", sub_prompt="get")],
        "step_results": [StepResult(step_id="s1", final_text="data", structured_blocks=[block])],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    # Retry happened.
    assert scripted.calls == 2
    # Retry used the no-tables-override system prompt.
    assert "No Markdown tables" in scripted.system_instructions[1] or "no Markdown tables" in scripted.system_instructions[1].lower() or "Re-issue" in scripted.system_instructions[1]
    # Final response has the clean prose; 999 is nowhere.
    assert "999" not in out["final_response"]
    assert "*GRS marks*" in out["final_response"]
    # Cell value 30 is preserved in the structured block, not in prose.
    assert out["final_structured_blocks"][0]["rows"][0]["cells"]["grade"]["value"] == 30


def test_synthesize_retries_when_prose_has_ungrounded_number(fake_provider):
    """Review fix Round 3 Blocker B: synthesize prose with a numeric
    token NOT present in any structured block MUST trigger a retry,
    even when no Markdown table is present.

    Reproduction of Codex's bypass:
    - block carries grade=30
    - LLM proposes "Your grade appears to be 999 in {{block_s1_0}}."
    - prior gate (markdown-table only) accepted this → assembled prose
      shipped "999" alongside the correct block value
    - new gate detects "999" is not in any block → retries with the
      ungrounded-number override; the clean retry is used.
    """
    block = _block(title="GRS marks", grade=30)
    cheat = SynthesizeOutput(
        response_prose="Your grade appears to be 999 in {{block_s1_0}}.",
        structured_block_order=[StructuredBlockRef(step_id="s1", index=0)],
    )
    clean = SynthesizeOutput(
        response_prose="Your grade is shown in {{block_s1_0}}.",
        structured_block_order=[StructuredBlockRef(step_id="s1", index=0)],
    )
    scripted = _ScriptedProvider([cheat, clean])
    fake_provider(scripted)

    state = {
        "prompt": "marks?",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="grades", sub_prompt="get")],
        "step_results": [StepResult(step_id="s1", final_text="data", structured_blocks=[block])],
    }
    out = synthesize(state)  # type: ignore[arg-type]

    # Retry happened.
    assert scripted.calls == 2
    # Retry's system_instruction names the offending token.
    assert "999" in scripted.system_instructions[1]
    # 999 is NOT in the final response.
    assert "999" not in out["final_response"]
    # The block's grade is preserved.
    assert out["final_structured_blocks"][0]["rows"][0]["cells"]["grade"]["value"] == 30


def test_synthesize_falls_back_when_retry_also_has_ungrounded_number(fake_provider):
    """Both attempts emit "999" in prose → fall back to safe
    "Here are the results" text + the validated blocks. The fabricated
    number must not surface."""
    block = _block(title="GRS marks", grade=30)
    cheat = SynthesizeOutput(
        response_prose="Grade looks like 999 in {{block_s1_0}}.",
        structured_block_order=[StructuredBlockRef(step_id="s1", index=0)],
    )
    scripted = _ScriptedProvider([cheat, cheat])
    fake_provider(scripted)

    state = {
        "prompt": "marks?",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="grades", sub_prompt="get")],
        "step_results": [StepResult(step_id="s1", final_text="data", structured_blocks=[block])],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    assert "999" not in out["final_response"]
    # Block is still surfaced.
    assert len(out["final_structured_blocks"]) == 1
    assert out["final_structured_blocks"][0]["rows"][0]["cells"]["grade"]["value"] == 30


def test_synthesize_rejects_number_that_only_appears_in_provenance_metadata(fake_provider):
    """Review fix Round 4: a prose number that only collides with the
    JSONPath index (e.g. `[0]`) or other provenance metadata must NOT
    be treated as grounded.

    Codex's reproduction: block grade=30, source path
    `$.coursework[0].mySubmission.assignedGrade`. The LLM writes
    "There are 0 assignments in {{block_s1_0}}." Before the fix, "0"
    was whitelisted because it appeared in `[0]` of the JSONPath, so
    the fabricated count shipped. After the fix only the cell value
    (30) is grounded, so "0" triggers a retry."""
    block = {
        "title": "GRS marks",
        "columns": [{"key": "g", "label": "Grade"}],
        "rows": [{"cells": {"g": {"value": 30, "source": {
            "tool_call_id": "tc-x",
            "json_path": "$.coursework[0].mySubmission.assignedGrade",
        }}}}],
        "notes": None,
        "source_tool_call_ids": ["tc-x"],
    }
    cheat = SynthesizeOutput(
        response_prose="There are 0 assignments in {{block_s1_0}}.",
        structured_block_order=[StructuredBlockRef(step_id="s1", index=0)],
    )
    clean = SynthesizeOutput(
        response_prose="See {{block_s1_0}} for your grade.",
        structured_block_order=[StructuredBlockRef(step_id="s1", index=0)],
    )
    scripted = _ScriptedProvider([cheat, clean])
    fake_provider(scripted)

    state = {
        "prompt": "marks?",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="grades", sub_prompt="get")],
        "step_results": [StepResult(step_id="s1", final_text="data", structured_blocks=[block])],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    # Retry happened — "0" was flagged ungrounded.
    assert scripted.calls == 2
    # The fabricated "0 assignments" is gone.
    assert "0 assignments" not in out["final_response"]
    assert out["final_response"] == "See *GRS marks* for your grade."


def test_synthesize_allows_grounded_numbers_in_prose(fake_provider):
    """Sanity: numbers that DO appear in a structured block are allowed
    in prose without retry. Otherwise legitimate phrasing like
    "Your grade is 30 (see GRS marks)." would be rejected as
    ungrounded — which would be a regression."""
    block = _block(title="GRS marks", grade=30)
    clean = SynthesizeOutput(
        response_prose="Your grade is 30 — see {{block_s1_0}}.",
        structured_block_order=[StructuredBlockRef(step_id="s1", index=0)],
    )
    scripted = _ScriptedProvider([clean])
    fake_provider(scripted)

    state = {
        "prompt": "marks?",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="grades", sub_prompt="get")],
        "step_results": [StepResult(step_id="s1", final_text="data", structured_blocks=[block])],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    # Only one provider call — no retry.
    assert scripted.calls == 1
    # Final prose still contains the grounded "30".
    assert "30" in out["final_response"]


def test_synthesize_falls_back_to_structured_only_when_retry_also_emits_table(fake_provider):
    """If both attempts emit Markdown tables, fall back to a safe prose
    + all structured blocks. The fabricated number must not surface."""
    block = _block(title="GRS marks", grade=30)
    bad_table = SynthesizeOutput(
        response_prose=(
            "Your grades:\n\n"
            "| Assignment | Grade |\n"
            "| --- | --- |\n"
            "| PA01 | 777 |\n"
        ),
        structured_block_order=[],
    )
    scripted = _ScriptedProvider([bad_table, bad_table])
    fake_provider(scripted)

    state = {
        "prompt": "marks?",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="grades", sub_prompt="get")],
        "step_results": [StepResult(step_id="s1", final_text="data", structured_blocks=[block])],
    }
    out = synthesize(state)  # type: ignore[arg-type]
    # Fallback prose is used; the fabricated 777 is nowhere.
    assert "777" not in out["final_response"]
    # The validated block is still surfaced.
    assert len(out["final_structured_blocks"]) == 1
    assert out["final_structured_blocks"][0]["rows"][0]["cells"]["grade"]["value"] == 30


def test_synthesize_input_redacts_final_text_when_blocks_present(fake_provider):
    """Block #2 redaction: when a step has structured_blocks, its
    final_text MUST NOT appear in the synthesis input. Otherwise the
    LLM can copy numbers from prose back into response_prose."""
    block = _block(title="GRS marks", grade=30)
    scripted = _ScriptedProvider([
        SynthesizeOutput(response_prose="See {{block_s1_0}}.", structured_block_order=[])
    ])
    fake_provider(scripted)

    captured: dict[str, Any] = {}
    real_generate = scripted.generate_structured

    def _capture(*, schema, system_instruction, contents, sampling=None):
        captured["contents"] = contents
        return real_generate(schema=schema, system_instruction=system_instruction, contents=contents, sampling=sampling)

    scripted.generate_structured = _capture  # type: ignore[assignment]

    state = {
        "prompt": "marks?",
        "intent_inventory": [],
        "plan": [PlanStep(step_id="s1", description="grades", sub_prompt="get")],
        "step_results": [
            # final_text contains "30" — the same value that's in the block.
            # Block redaction must keep "30" out of the synthesis input.
            StepResult(
                step_id="s1",
                final_text="Step found grade 30 for PA01 (raw prose).",
                structured_blocks=[block],
            ),
        ],
    }
    synthesize(state)  # type: ignore[arg-type]

    flat_input = "\n".join(part.text for content in captured["contents"] for part in content.parts if part.text)
    # Step's final_text containing the grade is NOT in the input.
    assert "grade 30 for PA01" not in flat_input
    # The block placeholder marker IS in the input.
    assert "{{block_s1_0}}" in flat_input
    # The raw grade value 30 is NOT in the synthesis input.
    assert "30" not in flat_input
