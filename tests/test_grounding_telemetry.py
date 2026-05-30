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
    """Structured blocks ride as dicts with cells; the helper pulls
    cell values only."""
    block = {"rows": [{"cells": {"grade": {"value": 30}, "max": {"value": 31}}}]}
    assert extract_structured_block_numbers([block]) == {"30", "31"}


def test_extract_structured_block_numbers_ignores_provenance_metadata():
    """Review fix Round 4: numbers in json_path indices, tool_call_id,
    title, notes, column keys MUST NOT be treated as grounded — only
    rows[*].cells[*].value. Otherwise a JSONPath like
    $.coursework[0].assignedGrade would whitelist a fabricated prose '0'."""
    block = {
        "title": "GRS marks 2026",                       # 2026 must NOT count
        "columns": [{"key": "g1", "label": "Grade"}],    # g1 must NOT count
        "rows": [
            {"cells": {"g1": {"value": 30, "source": {
                "tool_call_id": "tc-42",                 # 42 must NOT count
                "json_path": "$.coursework[0].mySubmission.assignedGrade",  # 0 must NOT count
            }}}},
        ],
        "notes": "5 assignments total",                  # 5 must NOT count
        "source_tool_call_ids": ["tc-42"],
    }
    # Only the validated cell value 30 is grounded.
    assert extract_structured_block_numbers([block]) == {"30"}


def test_extract_structured_block_numbers_skips_unknown_and_bool_cells():
    """Cells with value='unknown' (null source) contribute no digits;
    boolean cells (True/False) are not numbers."""
    block = {
        "rows": [
            {"cells": {
                "grade": {"value": "unknown", "source": None},
                "late": {"value": True, "source": {"tool_call_id": "t", "json_path": "$.late"}},
                "max": {"value": 31, "source": {"tool_call_id": "t", "json_path": "$.max"}},
            }},
        ],
    }
    assert extract_structured_block_numbers([block]) == {"31"}


def test_extract_structured_block_numbers_malformed_block_no_crash():
    """Defensive: malformed blocks (non-dict, missing rows, non-dict
    cells) must not raise — observability never breaks chat."""
    assert extract_structured_block_numbers(["not a dict"]) == set()
    assert extract_structured_block_numbers([{"rows": "nope"}]) == set()
    assert extract_structured_block_numbers([{"rows": [{"cells": "nope"}]}]) == set()
    assert extract_structured_block_numbers([{"rows": [{"cells": {"g": "nope"}}]}]) == set()


# -- Emitter never raises ------------------------------------------------------


def test_emit_grounding_telemetry_swallows_failures(monkeypatch):
    """Even a broken emit_event must not break chat (invariant I4)."""
    import backend.observability.grounding as grounding

    def boom(*_a, **_kw):  # noqa: ANN002,ANN003
        raise RuntimeError("logger exploded")

    monkeypatch.setattr(grounding, "emit_event", boom)
    # Must not raise.
    emit_grounding_telemetry(session_id="sess", assistant_content="x", tool_calls=[])


# -- R6 alert (PR-3 #20) ------------------------------------------------------


def test_emit_grounding_alert_fires_on_impossible_combination(monkeypatch):
    """Ungrounded number in prose + no structured blocks → alert event
    emitted with severity, ungrounded tokens, and a response excerpt."""
    import backend.observability.grounding as grounding

    events: list[tuple[str, dict]] = []

    def _capture(name, *, metadata=None):
        events.append((name, dict(metadata or {})))

    monkeypatch.setattr(grounding, "emit_event", _capture)

    emit_grounding_telemetry(
        session_id="sess1",
        assistant_content="Your grade is 99/100",  # 99 and 100 are not in any source
        tool_calls=[],  # no tool calls → no source numbers
        structured_blocks=None,
    )

    alert_events = [e for e in events if e[0] == "numeric_grounding.alert"]
    assert len(alert_events) == 1
    payload = alert_events[0][1]
    assert payload["severity"] == "warn"
    assert payload["ungrounded_token_count"] == 2
    assert set(payload["ungrounded_tokens"]) == {"99", "100"}
    assert "99" in payload["response_excerpt"]


def test_emit_grounding_alert_quiet_when_blocks_present(monkeypatch):
    """If structured_blocks are present, the alert does NOT fire even if
    the cheap extractor flags some numbers as unaccounted. The block-
    rendering channel already passed the strict R2 validator; the
    extractor's false positives are absorbed."""
    import backend.observability.grounding as grounding

    events: list[tuple[str, dict]] = []
    monkeypatch.setattr(grounding, "emit_event",
                        lambda name, *, metadata=None: events.append((name, dict(metadata or {}))))

    block = {"title": "x", "rows": [{"cells": {"g": {"value": 30, "source": None}}}]}
    emit_grounding_telemetry(
        session_id="sess1",
        assistant_content="You have 5 messages and grade 99",  # 99 unaccounted in tool_calls
        tool_calls=[],
        structured_blocks=[block],
    )

    alert_events = [e for e in events if e[0] == "numeric_grounding.alert"]
    assert alert_events == []  # silent when blocks were rendered


def test_emit_grounding_alert_quiet_when_all_numbers_grounded(monkeypatch):
    """Numbers that ARE present in tool results don't trigger alert."""
    import backend.observability.grounding as grounding
    from backend.chat_engine import ToolExecution

    events: list[tuple[str, dict]] = []
    monkeypatch.setattr(grounding, "emit_event",
                        lambda name, *, metadata=None: events.append((name, dict(metadata or {}))))

    tool_call = ToolExecution(
        tool="gws_exec", argv=["x", "list"],
        result_json={"count": 5, "grade": 99}, exit_code=0, duration_ms=1,
    )
    emit_grounding_telemetry(
        session_id="sess1",
        assistant_content="You have 5 messages and grade 99",
        tool_calls=[tool_call],
        structured_blocks=None,
    )

    alert_events = [e for e in events if e[0] == "numeric_grounding.alert"]
    assert alert_events == []
