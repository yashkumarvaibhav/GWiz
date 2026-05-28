"""Provenance-validated structured table — R2's correctness primitive.

HALLUCINATION_MITIGATION_PLAN.md §5 R2 + §11 + §14 PR-2 #12. Defines:

- A JSONPath subset (`$`, `.field`, `[index]`) parser + resolver.
- The `validate_present_table` function which takes a `present_table` tool
  call's args plus the in-turn ToolExecution lookup and returns either
  the validated, normalised StructuredTable payload or a precise error
  string the LLM can act on.

Validation rule per cell (the binding contract):

- `source != null`:
  - source.tool_call_id must reference a ToolExecution from this turn.
  - source.json_path must resolve inside that ToolExecution.result_json.
  - The resolved value must equal `cell.value`, with the only allowed
    coercion being int↔float. No string→number, no rounding, no
    inference.
- `source == null`:
  - `cell.value` must equal the literal string "unknown". Anything else
    fails — null source is the only way to express "I don't know" and
    it must be explicit.

The validator is the deterministic guard the system relies on. R2's
prompt rule is reinforcement; this code is enforcement.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Protocol


# ---------------------------------------------------------------------------
# JSONPath subset
# ---------------------------------------------------------------------------


_PATH_TOKEN_RE = re.compile(r"\.([a-zA-Z_][a-zA-Z0-9_-]*)|\[(-?\d+)\]")

# Numeric tokens for the title/notes grounding check (review round 6).
# Mirrors backend.observability.grounding._NUMERIC_TOKEN_RE (digit runs
# with optional decimals and optional leading minus). Kept local so
# backend.core does not import backend.observability.
_NUMERIC_TOKEN_RE = re.compile(r"-?\d+(?:\.\d+)?")


class JsonPathError(ValueError):
    """Raised when a json_path string cannot be parsed by the subset."""


# Sentinel for "path did not resolve". Distinguishable from `None`, which
# is a legitimate JSON value.
_NOT_FOUND = object()


def parse_json_path(path: str) -> list[tuple[str, str | int]]:
    """Parse a path like `$.coursework[0].mySubmission.assignedGrade` into
    `[("field","coursework"), ("index",0), ("field","mySubmission"),
    ("field","assignedGrade")]`.

    Supported tokens: `$` (root, must be the leading character), `.field`
    (object key access), `[<int>]` (array index, may be negative).

    Unsupported by design: `[*]`, filters like `[?(...)]`, recursive
    descent `..`, slice expressions, function calls. Adding any of those
    would weaken the equality contract.
    """
    if not isinstance(path, str) or not path.startswith("$"):
        raise JsonPathError(f"json_path must start with '$': {path!r}")
    rest = path[1:]
    tokens: list[tuple[str, str | int]] = []
    pos = 0
    while pos < len(rest):
        match = _PATH_TOKEN_RE.match(rest, pos)
        if match is None:
            raise JsonPathError(
                f"cannot parse json_path at offset {pos + 1}: {path!r}"
            )
        if match.group(1) is not None:
            tokens.append(("field", match.group(1)))
        else:
            tokens.append(("index", int(match.group(2))))
        pos = match.end()
    return tokens


def resolve_json_path(payload: Any, tokens: Sequence[tuple[str, str | int]]) -> Any:
    """Walk parsed tokens against a JSON-shaped payload. Returns the
    resolved value, or `_NOT_FOUND` (private sentinel) if any step fails.
    Public callers should use `is_resolved`."""
    current = payload
    for kind, value in tokens:
        if kind == "field":
            if not isinstance(current, Mapping) or value not in current:
                return _NOT_FOUND
            current = current[value]
        elif kind == "index":
            if not isinstance(current, Sequence) or isinstance(current, (str, bytes)):
                return _NOT_FOUND
            try:
                current = current[value]  # type: ignore[index]
            except (IndexError, TypeError):
                return _NOT_FOUND
    return current


def is_resolved(value: Any) -> bool:
    """True iff the path resolved (i.e. value is not the not-found sentinel)."""
    return value is not _NOT_FOUND


# ---------------------------------------------------------------------------
# Cell equality
# ---------------------------------------------------------------------------


def values_equal(cell_value: Any, source_value: Any) -> bool:
    """Cell-vs-source equality. The ONLY allowed coercion is int↔float —
    `30` matches `30.0` but `30` does not match `"30"`.

    Booleans are handled explicitly because in Python `True == 1` and
    `False == 0`; treating them as numbers would silently flip a "yes/no"
    flag into a coincidental numeric match.
    """
    if cell_value is None or source_value is None:
        return cell_value is None and source_value is None
    if isinstance(cell_value, bool) or isinstance(source_value, bool):
        return (
            type(cell_value) is type(source_value)
            and cell_value == source_value
        )
    if isinstance(cell_value, (int, float)) and isinstance(source_value, (int, float)):
        return float(cell_value) == float(source_value)
    return cell_value == source_value


# ---------------------------------------------------------------------------
# Validator
# ---------------------------------------------------------------------------


class _HasResult(Protocol):
    result_json: Any
    id: str


def validate_present_table(
    args: Mapping[str, Any],
    tool_calls_by_id: Mapping[str, _HasResult],
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate a `present_table` tool call's args against this turn's
    ToolExecution provenance.

    Returns `(validated_block, None)` on success — the validated block is
    the normalised payload that becomes one entry in
    `TurnResult.metadata["structured_blocks"]` (PR-2 #13).

    Returns `(None, error_str)` on failure — the error string is short,
    actionable, and includes the exact failing path so the LLM can fix
    its next call.

    Raises nothing; all failures route through the error-string channel.
    """
    title = args.get("title")
    columns = args.get("columns")
    rows = args.get("rows")

    if not isinstance(title, str) or not title.strip():
        return None, "present_table.title must be a non-empty string"
    if not isinstance(columns, list) or not columns:
        return None, "present_table.columns must be a non-empty list"
    if not isinstance(rows, list):
        return None, "present_table.rows must be a list (can be empty)"

    column_keys: list[str] = []
    normalised_columns: list[dict[str, str]] = []
    seen_keys: set[str] = set()
    for col_idx, col in enumerate(columns):
        if not isinstance(col, Mapping):
            return None, f"present_table.columns[{col_idx}] must be an object"
        key = col.get("key")
        label = col.get("label")
        if not isinstance(key, str) or not key:
            return None, f"present_table.columns[{col_idx}].key must be a non-empty string"
        if not isinstance(label, str) or not label:
            return None, f"present_table.columns[{col_idx}].label must be a non-empty string"
        if key in seen_keys:
            return None, f"present_table.columns[{col_idx}].key {key!r} is duplicated"
        seen_keys.add(key)
        column_keys.append(key)
        normalised_columns.append({"key": key, "label": label})

    cited_tool_call_ids: set[str] = set()
    normalised_rows: list[dict[str, Any]] = []

    for row_idx, row in enumerate(rows):
        if not isinstance(row, Mapping):
            return None, f"present_table.rows[{row_idx}] must be an object"
        cells = row.get("cells")
        if not isinstance(cells, Mapping):
            return None, f"present_table.rows[{row_idx}].cells must be an object"

        normalised_cells: dict[str, dict[str, Any]] = {}
        for col_key in column_keys:
            cell = cells.get(col_key)
            if cell is None:
                return None, (
                    f"present_table.rows[{row_idx}].cells.{col_key} is missing"
                )
            if not isinstance(cell, Mapping):
                return None, (
                    f"present_table.rows[{row_idx}].cells.{col_key} must be an object"
                )
            if "value" not in cell or "source" not in cell:
                return None, (
                    f"present_table.rows[{row_idx}].cells.{col_key} must have both "
                    f"`value` and `source` (source may be null only when value=='unknown')"
                )

            value = cell["value"]
            source = cell["source"]

            if source is None:
                if value != "unknown":
                    return None, (
                        f"present_table.rows[{row_idx}].cells.{col_key}: value with "
                        f"null source must be the string 'unknown' (got {value!r})"
                    )
                normalised_cells[col_key] = {"value": "unknown", "source": None}
                continue

            if not isinstance(source, Mapping):
                return None, (
                    f"present_table.rows[{row_idx}].cells.{col_key}.source must be an "
                    f"object with tool_call_id and json_path, or null"
                )

            tcid = source.get("tool_call_id")
            jpath = source.get("json_path")
            if not isinstance(tcid, str) or not tcid:
                return None, (
                    f"present_table.rows[{row_idx}].cells.{col_key}.source.tool_call_id "
                    f"must be a non-empty string"
                )
            if not isinstance(jpath, str) or not jpath:
                return None, (
                    f"present_table.rows[{row_idx}].cells.{col_key}.source.json_path "
                    f"must be a non-empty string"
                )

            tool_call = tool_calls_by_id.get(tcid)
            if tool_call is None:
                available = sorted(tool_calls_by_id.keys())
                return None, (
                    f"present_table.rows[{row_idx}].cells.{col_key}.source.tool_call_id "
                    f"{tcid!r} is not a ToolExecution from this turn. "
                    f"Available ids: {available}"
                )

            try:
                tokens = parse_json_path(jpath)
            except JsonPathError as exc:
                return None, (
                    f"present_table.rows[{row_idx}].cells.{col_key}.source.json_path: {exc}"
                )

            resolved = resolve_json_path(tool_call.result_json, tokens)
            if not is_resolved(resolved):
                return None, (
                    f"present_table.rows[{row_idx}].cells.{col_key}: json_path "
                    f"{jpath!r} does not resolve inside tool_call {tcid}"
                )

            if not values_equal(value, resolved):
                return None, (
                    f"present_table.rows[{row_idx}].cells.{col_key}: cell value "
                    f"{value!r} does not equal source value {resolved!r} at "
                    f"json_path {jpath!r} of tool_call {tcid}"
                )

            normalised_cells[col_key] = {
                "value": value,
                "source": {"tool_call_id": tcid, "json_path": jpath},
            }
            cited_tool_call_ids.add(tcid)

        normalised_rows.append({"cells": normalised_cells})

    notes_raw = args.get("notes")
    notes = notes_raw if isinstance(notes_raw, str) and notes_raw else None

    # Review round 6/7 (High): title, notes, AND column labels are free
    # text the model writes, rendered verbatim by the frontend and NOT
    # covered by per-cell provenance. Without this check a model could
    # smuggle a fabricated number into any of them ("Class average: 87.5"
    # in notes, "Grade — median 91" in a column label) — the exact
    # fabricated-number class R2 exists to kill. Enforce that every numeric
    # token in these free-text fields also appears as a validated CELL
    # VALUE in this block. Counts/dates/figures must come from a cell.
    grounded_value_tokens: set[str] = set()
    for n_row in normalised_rows:
        for n_cell in n_row["cells"].values():
            grounded_value_tokens.update(_NUMERIC_TOKEN_RE.findall(str(n_cell["value"])))

    free_text_fields: list[tuple[str, str | None]] = [("title", title), ("notes", notes)]
    for n_col in normalised_columns:
        free_text_fields.append((f"columns[{n_col['key']}].label", n_col["label"]))

    for field_name, field_text in free_text_fields:
        if not field_text:
            continue
        ungrounded = set(_NUMERIC_TOKEN_RE.findall(field_text)) - grounded_value_tokens
        if ungrounded:
            return None, (
                f"present_table.{field_name} contains numeric tokens "
                f"{sorted(ungrounded)} that are not validated cell values in "
                f"this table. Numbers in the title, notes, and column labels "
                f"must come from a cited cell — do not state averages, "
                f"medians, counts, or other figures that aren't in the "
                f"table's cells. Rephrase the label without the number."
            )

    return {
        "title": title.strip(),
        "columns": normalised_columns,
        "rows": normalised_rows,
        "notes": notes,
        "source_tool_call_ids": sorted(cited_tool_call_ids),
    }, None
