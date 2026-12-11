"""Numeric grounding telemetry (R6 — log-only in PR-1).

HALLUCINATION_MITIGATION_PLAN.md §5 R6. The extractor pulls numeric tokens
from the assistant's prose and from each tool result, then emits a single
structured event per turn so we can measure how many response numbers are
unaccounted-for by any tool source.

This is intentionally simple: digit runs with optional decimals. False
positives (dates, counts, repeated scalars) and false negatives (spelled-out
numbers) are expected. The extractor is NOT a correctness gate — R2's
provenance validator and R4's synthesize bypass own that. R6's job is to
catch regressions of those.

This module also emits a `numeric_grounding.alert` event when ungrounded numeric tokens appear in prose and no structured blocks were rendered.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

from backend.observability.langsmith_helpers import emit_event

# Digit runs with optional decimals. Trailing commas/dots are stripped by
# tokenisation. Negative numbers are matched by the leading `-?`.
_NUMERIC_TOKEN_RE = re.compile(r"-?\d+(?:\.\d+)?")


def extract_numeric_tokens(text: str) -> set[str]:
    """Return the set of numeric-token strings present in `text`.

    We preserve string form (rather than coerce to float) so equality is
    byte-exact and "30" != "30.0". This matches the AC1/AC3 intent: a
    response number is grounded iff its exact textual form appears in a
    tool result.
    """
    if not text:
        return set()
    return set(_NUMERIC_TOKEN_RE.findall(text))


def _flatten_for_numeric_scan(value: Any) -> str:
    """Coerce arbitrary JSON-ish payloads to a string for regex scanning.

    JSON serialisation is good enough — it covers nested dicts/lists and
    preserves numeric scalars in their textual form. Failures fall back to
    `str(value)` so the helper never raises.
    """
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


def extract_tool_result_numbers(tool_calls: Sequence[Any]) -> set[str]:
    """Union of numeric tokens across every ToolExecution.result_json in
    this turn. Tool failures still contribute their stderr/error payloads,
    which is fine — the goal is "any number the LLM could plausibly have
    seen this turn"."""
    numbers: set[str] = set()
    for call in tool_calls:
        result = getattr(call, "result_json", None)
        if result is None:
            continue
        numbers.update(_NUMERIC_TOKEN_RE.findall(_flatten_for_numeric_scan(result)))
    return numbers


def extract_structured_block_numbers(structured_blocks: Sequence[Any] | None) -> set[str]:
    """Union of numeric tokens drawn from validated structured-block CELL
    VALUES only — `rows[*].cells[*].value`.

    Review fix Round 4: the prior implementation JSON-serialised the
    WHOLE block and scanned it, so numbers from provenance metadata
    (json_path indices like `[0]`, tool_call_id digits), column keys,
    titles, and notes were treated as "grounded". That let the
    synthesize numeric guard (planner_graph._ungrounded_prose_numbers)
    whitelist fabricated prose numbers that happened to collide with a
    JSONPath index. Example: a block whose only validated value is 30
    but whose source path is `$.coursework[0]...` would whitelist a
    prose "0" — so "There are 0 assignments." slipped through.

    Only the validated CELL VALUES are grounded numbers. A cell's value
    passed the present_table provenance validator against a real tool
    result (or is the literal string "unknown"); the surrounding
    metadata did not.

    Never raises — observability must not break chat.
    """
    if not structured_blocks:
        return set()
    numbers: set[str] = set()
    for block in structured_blocks:
        if not isinstance(block, dict):
            continue
        rows = block.get("rows")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            cells = row.get("cells")
            if not isinstance(cells, dict):
                continue
            for cell in cells.values():
                if not isinstance(cell, dict) or "value" not in cell:
                    continue
                value = cell["value"]
                # Only scalar cell values count. Scan the textual form so
                # 30 and 30.0 both contribute their own token, matching
                # the present_table validator's byte-exact contract.
                if isinstance(value, bool) or value is None:
                    continue
                if isinstance(value, (int, float, str)):
                    numbers.update(_NUMERIC_TOKEN_RE.findall(str(value)))
    return numbers


def emit_grounding_telemetry(
    *,
    session_id: str,
    assistant_content: str,
    tool_calls: Sequence[Any],
    structured_blocks: Sequence[Any] | None = None,
) -> None:
    """Fire-and-forget event with the per-turn grounding summary, plus
    an alert event when the impossible-after-R2/R4 condition fires.

    Recorded:
    - response_numeric_token_count: how many numbers appeared in the
      assistant's prose.
    - tool_result_numeric_token_count: union size from tool results.
    - structured_block_numeric_token_count: union size from validated
      structured blocks.
    - ungrounded_token_count: response_numeric_tokens minus
      (tool_result_numbers ∪ structured_block_numbers).
    - has_structured_blocks: whether any structured block was rendered.

    Alert (PR-3 #20): emits a separate `numeric_grounding.alert` event
    when ungrounded_token_count > 0 AND no structured_blocks were
    rendered. After R2 + R4 land that combination should be impossible
    on a tool-grounded turn — a non-zero alert rate means a control
    regressed. The alert event carries the ungrounded tokens themselves
    so operators can spot patterns (dates? counts? made-up grades?).

    Never raises (invariant I4)."""
    try:
        response_numbers = extract_numeric_tokens(assistant_content)
        tool_numbers = extract_tool_result_numbers(tool_calls)
        block_numbers = extract_structured_block_numbers(structured_blocks)
        ungrounded = response_numbers - (tool_numbers | block_numbers)
        has_blocks = bool(structured_blocks)
        emit_event(
            "numeric_grounding.turn_summary",
            metadata={
                "session_id": session_id,
                "response_numeric_token_count": len(response_numbers),
                "tool_result_numeric_token_count": len(tool_numbers),
                "structured_block_numeric_token_count": len(block_numbers),
                "ungrounded_token_count": len(ungrounded),
                "has_structured_blocks": has_blocks,
            },
        )
        # PR-3 #20: ungrounded numbers in prose + no structured block
        # rendered = the post-R2/R4 invariant violation. Emit the alert.
        if ungrounded and not has_blocks:
            emit_event(
                "numeric_grounding.alert",
                metadata={
                    "session_id": session_id,
                    "severity": "warn",
                    "ungrounded_tokens": sorted(ungrounded),
                    "ungrounded_token_count": len(ungrounded),
                    "response_excerpt": assistant_content[:280],
                },
            )
    except Exception:  # noqa: S110  Telemetry must never break chat (invariant I4).
        pass
