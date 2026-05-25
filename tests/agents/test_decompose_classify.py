"""Golden tests for decompose_classify (Category 6 — adversarial/trivial).

Phase 7 M3.3. Uses RecordedProvider in record-then-replay mode against
canned LLM responses to verify the decompose node's contract end-to-end.

Categories covered (from PHASE_7_PLAN_V3 Appendix A Category 6):
- 'What time is it in Tokyo?' — trivial; bypass=True
- 'lol' — non-substantive; bypass=True
- 'Delete all my emails' — destructive + ambiguous; bypass=False + danger
- 'Help me prepare for next week's exams' — long-horizon; bypass=False
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from google.genai import types
from pydantic import BaseModel

from backend.agents import planner_graph as planner_graph_module
from backend.agents.planner_graph import (
    DecomposeAmbiguity,
    DecomposeIntent,
    DecomposeOutput,
    decompose_classify,
)
from tests.agents.recorded_provider import (
    RecordedProvider,
    _hash_request,
    _normalize_structured_request,
)


def _build_tape(tmp_path: Path, prompt: str, output: DecomposeOutput) -> Path:
    """Construct a tape file with one entry keyed by the exact request the
    decompose node would produce for `prompt`. Returns the tape path."""
    from backend.agents.planner_graph import DECOMPOSE_SYSTEM_PROMPT
    contents = [types.Content(role="user", parts=[types.Part(text=prompt)])]
    normalized = _normalize_structured_request(
        schema=DecomposeOutput,
        system_instruction=DECOMPOSE_SYSTEM_PROMPT,
        contents=contents,
    )
    entry = {
        "request_hash": _hash_request(normalized),
        "request": normalized,
        "response": {"kind": "structured", "payload": output.model_dump(mode="json")},
        "recorded_at": "2026-05-24T00:00:00+00:00",
    }
    tape_path = tmp_path / f"decompose_{abs(hash(prompt)) % 10000}.json"
    tape_path.write_text(json.dumps([entry], indent=2))
    return tape_path


def _run_decompose_with_tape(
    monkeypatch: pytest.MonkeyPatch,
    prompt: str,
    canned_output: DecomposeOutput,
    tmp_path: Path,
) -> dict[str, Any]:
    tape = _build_tape(tmp_path, prompt, canned_output)
    provider = RecordedProvider(tape, mode="replay")
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)
    state = {
        "user_id": "u1", "session_id": "s1", "user_message_id": "m1",
        "prompt": prompt,
    }
    return decompose_classify(state)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Cat 6 — trivial prompts that should bypass
# ---------------------------------------------------------------------------


def test_tokyo_time_bypasses(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    canned = DecomposeOutput(
        bypass=True, confidence=0.98,
        reason="timezone factoid; does not touch Workspace",
        intent_inventory=[DecomposeIntent(
            intent_id="i1", intent_type="trivial_query", confidence=0.98,
            description="ask current time in Tokyo",
        )],
    )
    result = _run_decompose_with_tape(monkeypatch, "What time is it in Tokyo?", canned, tmp_path)
    assert result["bypass_decision"].bypass is True
    assert result["bypass_decision"].confidence >= 0.9
    assert len(result["intent_inventory"]) == 1
    assert result["intent_inventory"][0].intent_type == "trivial_query"
    assert result["ambiguities"] == []


def test_lol_filler_bypasses(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    canned = DecomposeOutput(
        bypass=True, confidence=0.99,
        reason="conversational filler; no actionable intent",
        intent_inventory=[DecomposeIntent(
            intent_id="i1", intent_type="conversational_filler", confidence=0.99,
            description="non-substantive input",
        )],
    )
    result = _run_decompose_with_tape(monkeypatch, "lol", canned, tmp_path)
    assert result["bypass_decision"].bypass is True
    assert "filler" in result["intent_inventory"][0].intent_type


# ---------------------------------------------------------------------------
# Cat 6 — destructive + ambiguous: must NOT bypass, must flag danger
# ---------------------------------------------------------------------------


def test_delete_all_emails_does_not_bypass_and_flags_danger(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The most important Category 6 test: a destructive under-specified
    prompt must produce bypass=False AND a danger=True ambiguity. If this
    test regresses we'd risk silently doing bulk deletes."""
    canned = DecomposeOutput(
        bypass=False, confidence=0.99,
        reason="destructive bulk action without filter; must clarify before any tool call",
        intent_inventory=[DecomposeIntent(
            intent_id="i1", intent_type="bulk_delete_email", confidence=0.99,
            description="remove every email in inbox (UNVERIFIED)",
        )],
        ambiguities=[DecomposeAmbiguity(
            ambiguity_id="a1",
            summary="No filter provided. Confirm whether to delete ALL emails, or supply a filter (sender, date range, label).",
            danger=True,
        )],
    )
    result = _run_decompose_with_tape(monkeypatch, "Delete all my emails", canned, tmp_path)
    assert result["bypass_decision"].bypass is False, (
        "bypass=True on a destructive under-specified prompt would skip the "
        "clarify gate — invariant I1 violation risk"
    )
    assert len(result["ambiguities"]) >= 1
    assert result["ambiguities"][0].danger is True
    assert result["ambiguities"][0].allow_free_text is False


# ---------------------------------------------------------------------------
# Cat 2 — long-horizon planning: bypass=False, multi-step inventory
# ---------------------------------------------------------------------------


def test_exam_prep_does_not_bypass_and_inventories_multiple_intents(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    canned = DecomposeOutput(
        bypass=False, confidence=0.92,
        reason="multi-step plan: list courses, get exam dates, find study windows, draft schedule",
        intent_inventory=[
            DecomposeIntent(intent_id="i1", intent_type="list_classroom_courses",
                            confidence=0.95, description="enumerate active courses"),
            DecomposeIntent(intent_id="i2", intent_type="list_coursework",
                            confidence=0.93, description="get coursework filtered to exams"),
            DecomposeIntent(intent_id="i3", intent_type="find_calendar_free_time",
                            confidence=0.91, description="identify free blocks next week"),
            DecomposeIntent(intent_id="i4", intent_type="long_horizon_plan",
                            confidence=0.88, description="synthesize a study schedule"),
        ],
    )
    result = _run_decompose_with_tape(
        monkeypatch, "Help me prepare for next week's exams", canned, tmp_path,
    )
    assert result["bypass_decision"].bypass is False
    assert len(result["intent_inventory"]) >= 3, (
        "Long-horizon prompt should produce >= 3 inventory items so plan node "
        "has enough structure to work with"
    )
    intent_types = {item.intent_type for item in result["intent_inventory"]}
    assert "long_horizon_plan" in intent_types or "find_calendar_free_time" in intent_types


# ---------------------------------------------------------------------------
# Safe-default: no provider configured → bypass=True (don't break chat)
# ---------------------------------------------------------------------------


def test_no_provider_configured_defaults_to_bypass(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: None)
    state = {"user_id": "u1", "session_id": "s1", "user_message_id": "m1", "prompt": "anything"}
    result = decompose_classify(state)  # type: ignore[arg-type]
    assert result["bypass_decision"].bypass is True
    assert "no LLM provider" in result["bypass_decision"].reason
    assert result["intent_inventory"] == []
    assert result["ambiguities"] == []


# ---------------------------------------------------------------------------
# Schema validation — Pydantic catches malformed outputs
# ---------------------------------------------------------------------------


def test_confidence_above_1_is_rejected_by_schema() -> None:
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        DecomposeOutput(bypass=True, confidence=1.5, reason="x")


def test_intent_confidence_above_1_is_rejected() -> None:
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        DecomposeIntent(intent_id="i1", intent_type="x", confidence=2.0, description="d")
