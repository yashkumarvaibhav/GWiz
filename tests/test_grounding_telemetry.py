"""Unit tests for R6 numeric grounding telemetry.

HALLUCINATION_MITIGATION_PLAN.md §5 R6, §14 PR-1 #5. The extractor is
intentionally simple and is observability-only; structural correctness is
owned by R2's provenance validator (PR-2) and R4's synthesize bypass (PR-2).
The tests below pin down the extractor's contract and the ungrounded-count
arithmetic.
"""

from __future__ import annotations

from backend.chat_engine import ToolExecution
from backend.observability.grounding import (
    emit_grounding_telemetry,
    extract_numeric_tokens,
    extract_structured_block_numbers,
    extract_tool_result_numbers,
)


# -- Numeric token extractor ---------------------------------------------------


def test_extract_numeric_tokens_basic_digits():
    assert extract_numeric_tokens("PA01 got 30/31") == {"01", "30", "31"}


def test_extract_numeric_tokens_decimals_preserved():
    assert extract_numeric_tokens("score 95.5 of 100") == {"95.5", "100"}


def test_extract_numeric_tokens_negatives():
    assert extract_numeric_tokens("delta -5 from baseline") == {"-5"}


def test_extract_numeric_tokens_empty_string():
    assert extract_numeric_tokens("") == set()


def test_extract_numeric_tokens_no_numbers():
    assert extract_numeric_tokens("hello world") == set()


def test_extract_numeric_tokens_byte_exact_form():
    """'30' and '30.0' are distinct tokens — the extractor preserves
    textual form so equality is byte-exact, matching AC1's intent."""
    found = extract_numeric_tokens("got 30 of max 30.0")
    assert "30" in found
    assert "30.0" in found


# -- Tool-result numbers -------------------------------------------------------


def test_extract_tool_result_numbers_walks_nested_json():
    call = ToolExecution(
        tool="gws_exec",
        argv=["classroom", "list"],
        result_json={"courses": [{"id": "abc", "students": 25}, {"id": "def", "students": 14}]},
        exit_code=0,
        duration_ms=1,
    )
    numbers = extract_tool_result_numbers([call])
    assert "25" in numbers
    assert "14" in numbers


def test_extract_tool_result_numbers_unions_across_calls():
    c1 = ToolExecution(tool="gws_exec", argv=["a", "list"], result_json={"n": 1}, exit_code=0, duration_ms=1)
    c2 = ToolExecution(tool="gws_exec", argv=["b", "list"], result_json={"n": 2}, exit_code=0, duration_ms=1)
    assert extract_tool_result_numbers([c1, c2]) == {"1", "2"}


def test_extract_tool_result_numbers_skips_none_results():
    c = ToolExecution(tool="gws_exec", argv=["x"], result_json=None, exit_code=2, duration_ms=1)
    assert extract_tool_result_numbers([c]) == set()


# -- Structured-block numbers --------------------------------------------------


def test_extract_structured_block_numbers_handles_none():
    assert extract_structured_block_numbers(None) == set()


def test_extract_structured_block_numbers_handles_empty_list():
    assert extract_structured_block_numbers([]) == set()


def test_extract_structured_block_numbers_from_dict():
    """Once PR-2 lands, structured blocks ride as dicts with cells; the
    helper should flatten them and pick up cell values."""
    block = {"rows": [{"cells": {"grade": {"value": 30}, "max": {"value": 31}}}]}
    assert extract_structured_block_numbers([block]) == {"30", "31"}


# -- Emitter never raises ------------------------------------------------------


def test_emit_grounding_telemetry_swallows_failures(monkeypatch):
    """Even a broken emit_event must not break chat (invariant I4)."""
    import backend.observability.grounding as grounding

    def boom(*_a, **_kw):  # noqa: ANN002,ANN003
        raise RuntimeError("logger exploded")

    monkeypatch.setattr(grounding, "emit_event", boom)
    # Must not raise.
    emit_grounding_telemetry(session_id="sess", assistant_content="x", tool_calls=[])
