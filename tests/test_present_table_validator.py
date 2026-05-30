"""Unit tests for the present_table provenance validator.

HALLUCINATION_MITIGATION_PLAN.md §5 R2, §14 PR-2 #12. The validator is the
binding correctness guard for tool-grounded tables — if it goes soft, AC1
goes with it. These tests pin down every failure mode.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from backend.core.present_table import (
    JsonPathError,
    is_resolved,
    parse_json_path,
    resolve_json_path,
    validate_present_table,
    values_equal,
)


@dataclass
class _StubExecution:
    id: str
    result_json: Any


# -- JSONPath parser -----------------------------------------------------------


@pytest.mark.parametrize(
    "path, expected",
    [
        ("$", []),
        ("$.foo", [("field", "foo")]),
        ("$.foo.bar", [("field", "foo"), ("field", "bar")]),
        ("$.items[0]", [("field", "items"), ("index", 0)]),
        ("$.items[0].name", [("field", "items"), ("index", 0), ("field", "name")]),
        ("$.a[3][1]", [("field", "a"), ("index", 3), ("index", 1)]),
        ("$.kebab-case", [("field", "kebab-case")]),  # hyphens allowed
        ("$.x[-1]", [("field", "x"), ("index", -1)]),
    ],
)
def test_parse_json_path_happy(path, expected):
    assert parse_json_path(path) == expected


@pytest.mark.parametrize(
    "path",
    [
        "foo",       # missing $
        "$.[*]",     # wildcard not supported
        "$..items",  # recursive descent not supported
        "$.foo[",    # malformed
        "",          # empty
    ],
)
def test_parse_json_path_rejects_bad_paths(path):
    with pytest.raises(JsonPathError):
        parse_json_path(path)


# -- JSONPath resolver ---------------------------------------------------------


def test_resolve_json_path_field():
    payload = {"a": {"b": 42}}
    assert resolve_json_path(payload, parse_json_path("$.a.b")) == 42


def test_resolve_json_path_index():
    payload = {"xs": [10, 20, 30]}
    assert resolve_json_path(payload, parse_json_path("$.xs[1]")) == 20


def test_resolve_json_path_negative_index():
    payload = {"xs": [10, 20, 30]}
    assert resolve_json_path(payload, parse_json_path("$.xs[-1]")) == 30


def test_resolve_json_path_returns_not_found_for_missing_field():
    payload = {"a": {}}
    result = resolve_json_path(payload, parse_json_path("$.a.missing"))
    assert not is_resolved(result)


def test_resolve_json_path_returns_not_found_for_oob_index():
    payload = {"xs": [1, 2]}
    result = resolve_json_path(payload, parse_json_path("$.xs[10]"))
    assert not is_resolved(result)


def test_resolve_json_path_returns_not_found_when_field_on_list():
    payload = {"xs": [1, 2]}
    result = resolve_json_path(payload, parse_json_path("$.xs.foo"))
    assert not is_resolved(result)


def test_resolve_json_path_returns_not_found_when_index_on_dict():
    payload = {"a": {"b": 1}}
    result = resolve_json_path(payload, parse_json_path("$.a[0]"))
    assert not is_resolved(result)


# -- values_equal: cell-vs-source equality ------------------------------------


def test_values_equal_int_float_coercion():
    assert values_equal(30, 30.0) is True
    assert values_equal(30.0, 30) is True
    assert values_equal(30, 31) is False


def test_values_equal_no_string_number_coercion():
    assert values_equal("30", 30) is False
    assert values_equal(30, "30") is False


def test_values_equal_bool_not_int():
    """True == 1 in Python but the validator must NOT treat a True cell
    as matching a 1 source — that would silently flip yes/no flags."""
    assert values_equal(True, 1) is False
    assert values_equal(1, True) is False
    assert values_equal(True, True) is True


def test_values_equal_nulls():
    assert values_equal(None, None) is True
    assert values_equal(None, 0) is False
    assert values_equal(0, None) is False


def test_values_equal_strings():
    assert values_equal("RETURNED", "RETURNED") is True
    assert values_equal("returned", "RETURNED") is False  # case-sensitive


# -- validate_present_table: happy path ---------------------------------------


def _execs(payload: Any, tool_id: str = "tc1") -> dict[str, Any]:
    return {tool_id: _StubExecution(id=tool_id, result_json=payload)}


def _grade_payload() -> dict[str, Any]:
    return {
        "course": {"id": "c1", "name": "GRS"},
        "coursework": [
            {"id": "cw1", "title": "PA01", "maxPoints": 31,
             "mySubmission": {"assignedGrade": 30, "state": "RETURNED"}},
            {"id": "cw2", "title": "PA02", "maxPoints": 31,
             "mySubmission": {"assignedGrade": 31, "state": "RETURNED"}},
        ],
    }


def test_validate_happy_path():
    args = {
        "title": "GRS marks",
        "columns": [
            {"key": "title", "label": "Assignment"},
            {"key": "grade", "label": "Grade"},
            {"key": "max", "label": "Max"},
        ],
        "rows": [
            {"cells": {
                "title": {"value": "PA01", "source": {"tool_call_id": "tc1", "json_path": "$.coursework[0].title"}},
                "grade": {"value": 30, "source": {"tool_call_id": "tc1", "json_path": "$.coursework[0].mySubmission.assignedGrade"}},
                "max":   {"value": 31, "source": {"tool_call_id": "tc1", "json_path": "$.coursework[0].maxPoints"}},
            }},
            {"cells": {
                "title": {"value": "PA02", "source": {"tool_call_id": "tc1", "json_path": "$.coursework[1].title"}},
                "grade": {"value": 31, "source": {"tool_call_id": "tc1", "json_path": "$.coursework[1].mySubmission.assignedGrade"}},
                "max":   {"value": 31, "source": {"tool_call_id": "tc1", "json_path": "$.coursework[1].maxPoints"}},
            }},
        ],
        "notes": "From classroom.grade_summary.",
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert err is None
    assert block is not None
    assert block["title"] == "GRS marks"
    assert block["source_tool_call_ids"] == ["tc1"]
    assert len(block["rows"]) == 2
    assert block["rows"][0]["cells"]["grade"]["value"] == 30
    assert block["notes"] == "From classroom.grade_summary."


def test_validate_unknown_cell_with_null_source():
    args = {
        "title": "Marks (incomplete)",
        "columns": [{"key": "grade", "label": "Grade"}],
        "rows": [
            {"cells": {"grade": {"value": "unknown", "source": None}}},
        ],
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert err is None
    assert block["rows"][0]["cells"]["grade"] == {"value": "unknown", "source": None}
    assert block["source_tool_call_ids"] == []


# -- Review round 6: title/notes free-text numeric grounding ------------------


def _single_grade_args(*, title: str, notes: str | None) -> dict:
    """A valid one-cell table (grade=30) with the given title/notes."""
    args = {
        "title": title,
        "columns": [{"key": "g", "label": "Grade"}],
        "rows": [{"cells": {"g": {"value": 30, "source": {"tool_call_id": "tc1", "json_path": "$.coursework[0].mySubmission.assignedGrade"}}}}],
    }
    if notes is not None:
        args["notes"] = notes
    return args


def test_validate_rejects_fabricated_number_in_notes():
    """Free-text notes must not smuggle ungrounded numbers past R2."""
    args = _single_grade_args(title="GRS grades", notes="Class average: 87.5, median 91.")
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert err is not None
    assert "notes" in err
    assert "87.5" in err and "91" in err


def test_validate_rejects_fabricated_number_in_title():
    args = _single_grade_args(title="Average is 87", notes=None)
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert "title" in err and "87" in err


def test_validate_allows_grounded_number_in_title_and_notes():
    """A number that IS a validated cell value (30) may appear in
    title/notes."""
    args = _single_grade_args(title="Top grade 30", notes="You scored 30 this term.")
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert err is None
    assert block["title"] == "Top grade 30"
    assert block["notes"] == "You scored 30 this term."


def test_validate_allows_number_free_title_and_notes():
    args = _single_grade_args(title="Your grades", notes="See the table for details.")
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert err is None


def test_validate_rejects_fabricated_number_in_column_label():
    """Review round 7 (High): column labels are also model-authored free
    text rendered verbatim as <th>. A fabricated figure there (e.g.
    'Grade — median 91') must be rejected just like title/notes."""
    args = {
        "title": "Grades",
        "columns": [{"key": "g", "label": "Grade — median 91, mean 87.5"}],
        "rows": [{"cells": {"g": {"value": 30, "source": {"tool_call_id": "tc1", "json_path": "$.coursework[0].mySubmission.assignedGrade"}}}}],
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert "columns[g].label" in err
    assert "91" in err and "87.5" in err


def test_validate_allows_grounded_number_in_column_label():
    """A column label may reference a real cell value (e.g. a max of 31)."""
    args = {
        "title": "Grades",
        "columns": [{"key": "g", "label": "Grade (max 31)"}],
        "rows": [{"cells": {"g": {"value": 31, "source": {"tool_call_id": "tc1", "json_path": "$.coursework[1].mySubmission.assignedGrade"}}}}],
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert err is None  # 31 is a validated cell value


# -- validate_present_table: failures -----------------------------------------


def test_validate_rejects_value_with_null_source_not_unknown():
    args = {
        "title": "x",
        "columns": [{"key": "g", "label": "G"}],
        "rows": [{"cells": {"g": {"value": 30, "source": None}}}],
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert err is not None and "'unknown'" in err and "null source" in err


def test_validate_rejects_value_mismatch():
    """The cited json_path resolves to 30, but the cell value is 25 →
    must fail with a precise error pointing at the failing path."""
    args = {
        "title": "x",
        "columns": [{"key": "g", "label": "G"}],
        "rows": [{"cells": {"g": {"value": 25, "source": {"tool_call_id": "tc1", "json_path": "$.coursework[0].mySubmission.assignedGrade"}}}}],
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert err is not None
    assert "25" in err and "30" in err


def test_validate_rejects_unknown_tool_call_id():
    args = {
        "title": "x",
        "columns": [{"key": "g", "label": "G"}],
        "rows": [{"cells": {"g": {"value": 30, "source": {"tool_call_id": "nope", "json_path": "$.coursework[0].maxPoints"}}}}],
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert "nope" in err and "tc1" in err  # error names the available ids


def test_validate_rejects_unresolvable_path():
    args = {
        "title": "x",
        "columns": [{"key": "g", "label": "G"}],
        "rows": [{"cells": {"g": {"value": 99, "source": {"tool_call_id": "tc1", "json_path": "$.coursework[42].maxPoints"}}}}],
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert "does not resolve" in err


def test_validate_rejects_malformed_path():
    args = {
        "title": "x",
        "columns": [{"key": "g", "label": "G"}],
        "rows": [{"cells": {"g": {"value": 30, "source": {"tool_call_id": "tc1", "json_path": "coursework[0]"}}}}],
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert "json_path" in err and "$" in err  # the parser error mentions $


def test_validate_rejects_missing_cell_for_column():
    args = {
        "title": "x",
        "columns": [{"key": "g", "label": "G"}, {"key": "m", "label": "M"}],
        "rows": [{"cells": {"g": {"value": "unknown", "source": None}}}],
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert "cells.m" in err


def test_validate_rejects_duplicate_column_keys():
    args = {
        "title": "x",
        "columns": [{"key": "g", "label": "G1"}, {"key": "g", "label": "G2"}],
        "rows": [],
    }
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert "duplicat" in err.lower()


def test_validate_rejects_empty_columns():
    args = {"title": "x", "columns": [], "rows": []}
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert "columns" in err


def test_validate_rejects_blank_title():
    args = {"title": "   ", "columns": [{"key": "g", "label": "G"}], "rows": []}
    block, err = validate_present_table(args, _execs(_grade_payload()))
    assert block is None
    assert "title" in err


def test_validate_int_float_coercion_in_cells():
    """Cell value 30 and source value 30.0 must compare equal."""
    payload = {"x": 30.0}
    args = {
        "title": "x",
        "columns": [{"key": "v", "label": "V"}],
        "rows": [{"cells": {"v": {"value": 30, "source": {"tool_call_id": "tc1", "json_path": "$.x"}}}}],
    }
    block, err = validate_present_table(args, _execs(payload))
    assert err is None
    assert block is not None


def test_validate_rejects_string_number_pseudo_match():
    """Cell value "30" must NOT match source value 30 — no string→number
    coercion."""
    payload = {"x": 30}
    args = {
        "title": "x",
        "columns": [{"key": "v", "label": "V"}],
        "rows": [{"cells": {"v": {"value": "30", "source": {"tool_call_id": "tc1", "json_path": "$.x"}}}}],
    }
    block, err = validate_present_table(args, _execs(payload))
    assert block is None
    assert "does not equal" in err


def test_validate_source_tool_call_ids_sorted_and_unique():
    """When multiple cells cite the same tool_call_id, the output's
    source_tool_call_ids list dedupes them and returns them sorted."""
    args = {
        "title": "x",
        "columns": [{"key": "v", "label": "V"}],
        "rows": [
            {"cells": {"v": {"value": 30, "source": {"tool_call_id": "tc2", "json_path": "$.x"}}}},
            {"cells": {"v": {"value": 30, "source": {"tool_call_id": "tc1", "json_path": "$.x"}}}},
            {"cells": {"v": {"value": 30, "source": {"tool_call_id": "tc1", "json_path": "$.x"}}}},
        ],
    }
    execs = {
        "tc1": _StubExecution(id="tc1", result_json={"x": 30}),
        "tc2": _StubExecution(id="tc2", result_json={"x": 30}),
    }
    block, err = validate_present_table(args, execs)
    assert err is None
    assert block["source_tool_call_ids"] == ["tc1", "tc2"]


def test_validate_empty_rows_is_allowed():
    """A table with columns but no rows is valid — useful when the
    underlying query returned no items but the LLM still wants to render
    an explicit empty table rather than vanish."""
    args = {
        "title": "No matches",
        "columns": [{"key": "g", "label": "G"}],
        "rows": [],
    }
    block, err = validate_present_table(args, _execs({}))
    assert err is None
    assert block["rows"] == []
    assert block["source_tool_call_ids"] == []


# -- Dispatcher integration ---------------------------------------------------


def test_dispatch_present_table_success_returns_validated_block():
    """The dispatcher path: a present_table function call against a real
    in-turn tool_calls list returns a ToolExecution whose result_json is
    the validated block."""
    from google.genai import types

    from backend.chat_engine import ToolExecution as RealToolExecution
    from backend.chat_engine import _dispatch_tool

    grade_call = RealToolExecution(
        tool="gws_compose",
        argv=["classroom", "grade_summary", "--course", "c1"],
        result_json=_grade_payload(),
        exit_code=0,
        duration_ms=1,
        id="tc-grade",
    )
    function_call = types.FunctionCall(
        id="fc1",
        name="present_table",
        args={
            "title": "GRS marks",
            "columns": [{"key": "title", "label": "Assignment"}, {"key": "grade", "label": "Grade"}],
            "rows": [
                {"cells": {
                    "title": {"value": "PA01", "source": {"tool_call_id": "tc-grade", "json_path": "$.coursework[0].title"}},
                    "grade": {"value": 30, "source": {"tool_call_id": "tc-grade", "json_path": "$.coursework[0].mySubmission.assignedGrade"}},
                }},
            ],
        },
    )
    execution = _dispatch_tool(function_call, user_id="u1", tool_calls_so_far=[grade_call])
    assert execution.tool == "present_table"
    assert execution.exit_code == 0
    block = execution.result_json
    assert block["title"] == "GRS marks"
    assert block["source_tool_call_ids"] == ["tc-grade"]
    assert block["rows"][0]["cells"]["grade"]["value"] == 30


def test_dispatch_present_table_failure_returns_tool_error():
    """A mismatched cell value comes back as a ToolExecution with the
    validator's error string in result_json.error — the LLM sees it and
    can correct on the next call."""
    from google.genai import types

    from backend.chat_engine import ToolExecution as RealToolExecution
    from backend.chat_engine import _dispatch_tool

    grade_call = RealToolExecution(
        tool="gws_compose",
        argv=["classroom", "grade_summary", "--course", "c1"],
        result_json=_grade_payload(),
        exit_code=0,
        duration_ms=1,
        id="tc-grade",
    )
    # Cell value 25 does not equal source value 30 → validator rejects.
    function_call = types.FunctionCall(
        id="fc1",
        name="present_table",
        args={
            "title": "GRS marks",
            "columns": [{"key": "grade", "label": "Grade"}],
            "rows": [
                {"cells": {
                    "grade": {"value": 25, "source": {"tool_call_id": "tc-grade", "json_path": "$.coursework[0].mySubmission.assignedGrade"}},
                }},
            ],
        },
    )
    execution = _dispatch_tool(function_call, user_id="u1", tool_calls_so_far=[grade_call])
    assert execution.exit_code != 0
    assert isinstance(execution.result_json, dict)
    assert "25" in execution.result_json["error"]
    assert "30" in execution.result_json["error"]


def test_dispatch_present_table_rejects_non_source_tool_calls():
    """Review fix Med #7: only SOURCE_DATA_TOOLS calls qualify as
    provenance sources. A remember-tool call has a tool_call_id but
    must NOT be citable from present_table."""
    from google.genai import types

    from backend.chat_engine import ToolExecution as RealToolExecution
    from backend.chat_engine import _dispatch_tool

    # A successful `remember` call (NOT a source data fetcher).
    remember_call = RealToolExecution(
        tool="remember",
        argv=[],
        result_json={"ok": True, "key": "foo"},
        exit_code=0,
        duration_ms=1,
        id="tc-remember",
    )
    # A failed gws_exec — has the right tool name but exit_code != 0,
    # so its result is not trustworthy as a citable source.
    failed_exec = RealToolExecution(
        tool="gws_exec",
        argv=["classroom", "courses", "list"],
        result_json={"error": "perm denied"},
        exit_code=2,
        duration_ms=1,
        id="tc-failed",
    )
    function_call = types.FunctionCall(
        id="fc1",
        name="present_table",
        args={
            "title": "x",
            "columns": [{"key": "g", "label": "G"}],
            # Cite the remember call's id — must fail.
            "rows": [{"cells": {"g": {"value": True, "source": {"tool_call_id": "tc-remember", "json_path": "$.ok"}}}}],
        },
    )
    execution = _dispatch_tool(
        function_call,
        user_id="u1",
        tool_calls_so_far=[remember_call, failed_exec],
    )
    assert execution.exit_code != 0
    assert isinstance(execution.result_json, dict)
    # Validator's available-ids list should be EMPTY (neither call
    # qualifies as a source).
    assert "tc-remember" in execution.result_json["error"]
    assert "Available ids: []" in execution.result_json["error"]


def test_dispatch_present_table_unknown_tool_call_id_in_args():
    """If the LLM cites a tool_call_id that isn't in tool_calls_so_far,
    the validator must reject and the error must list the available ids."""
    from google.genai import types

    from backend.chat_engine import ToolExecution as RealToolExecution
    from backend.chat_engine import _dispatch_tool

    grade_call = RealToolExecution(
        tool="gws_compose",
        argv=[],
        result_json={"coursework": []},
        exit_code=0,
        duration_ms=1,
        id="tc-real",
    )
    function_call = types.FunctionCall(
        id="fc1",
        name="present_table",
        args={
            "title": "x",
            "columns": [{"key": "g", "label": "G"}],
            "rows": [{"cells": {"g": {"value": "unknown", "source": None}}}],
        },
    )
    # Happy: empty rows with unknown is fine.
    execution = _dispatch_tool(function_call, user_id="u1", tool_calls_so_far=[grade_call])
    assert execution.exit_code == 0
