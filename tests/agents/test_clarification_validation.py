"""Fix-7 test: clarification answer validation against server-side allowlist.

Codex #7. Before fix, /sessions/.../clarifications/.../answer trusted
whatever the client posted. Malicious / buggy clients could submit
forged option_ids and the planner would receive them as if the user
had picked from the original list.

Fix: when the clarify node interrupts, _handle_interrupt stashes the
option allowlist + kind + validation rules into planner_runs.metadata_json.
The endpoint reads that and validates before resuming.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest
from fastapi import HTTPException

from backend.api.clarifications import (
    ClarificationAnswer,
    _validate_clarification_answer,
)
from backend.config.config import get_settings
from backend.persistence.db import initialize_database


@pytest.fixture
def temp_db(monkeypatch: pytest.MonkeyPatch) -> Path:
    tmpdir = tempfile.mkdtemp()
    db_path = Path(tmpdir) / "fix7.db"
    get_settings.cache_clear()
    s = get_settings()
    monkeypatch.setattr(s, "database_path", db_path, raising=True)
    initialize_database()
    yield db_path
    get_settings.cache_clear()


def _run_with_pending(meta: dict) -> dict:
    """Construct a planner_run-shaped dict with metadata_json set."""
    return {
        "id": "m1",
        "status": "interrupted_clarify",
        "metadata_json": json.dumps({"pending_clarification": meta}),
    }


# ---------------------------------------------------------------------------
# Allowlist enforcement (the load-bearing safety case)
# ---------------------------------------------------------------------------


def test_forged_option_id_rejected_with_400() -> None:
    run = _run_with_pending({
        "clarification_id": "clar_x",
        "kind": "single_choice",
        "option_ids": ["valid_a", "valid_b"],
        "free_text_allowed": False,
    })
    answer = ClarificationAnswer(selected_option_ids=["forged_xyz"], free_text=None)
    with pytest.raises(HTTPException) as exc_info:
        _validate_clarification_answer(run, answer)
    assert exc_info.value.status_code == 400
    assert "forged_xyz" in exc_info.value.detail


def test_valid_option_id_accepted() -> None:
    run = _run_with_pending({
        "clarification_id": "clar_x",
        "kind": "single_choice",
        "option_ids": ["valid_a", "valid_b"],
        "free_text_allowed": False,
    })
    answer = ClarificationAnswer(selected_option_ids=["valid_a"], free_text=None)
    _validate_clarification_answer(run, answer)  # no exception


def test_partial_forgery_rejected() -> None:
    """User selects one valid + one forged ID → reject because the
    forged one cannot be allowed through."""
    run = _run_with_pending({
        "clarification_id": "clar_x",
        "kind": "multi_choice",
        "option_ids": ["a", "b", "c"],
        "free_text_allowed": False,
        "validation": {"min_selections": 1},
    })
    answer = ClarificationAnswer(
        selected_option_ids=["a", "z_forged"], free_text=None,
    )
    with pytest.raises(HTTPException) as exc_info:
        _validate_clarification_answer(run, answer)
    assert exc_info.value.status_code == 400


def test_option_selection_rejected_when_allowlist_empty() -> None:
    run = _run_with_pending({
        "clarification_id": "clar_x",
        "kind": "free_text",
        "option_ids": [],
        "free_text_allowed": True,
    })
    answer = ClarificationAnswer(selected_option_ids=["forged_xyz"], free_text="typed answer")

    with pytest.raises(HTTPException) as exc_info:
        _validate_clarification_answer(run, answer)

    assert exc_info.value.status_code == 400
    assert "does not accept option selections" in exc_info.value.detail


# ---------------------------------------------------------------------------
# Kind-specific shape rules
# ---------------------------------------------------------------------------


def test_single_choice_requires_exactly_one() -> None:
    run = _run_with_pending({
        "kind": "single_choice", "option_ids": ["a", "b"],
        "free_text_allowed": False,
    })
    answer = ClarificationAnswer(selected_option_ids=["a", "b"], free_text=None)
    with pytest.raises(HTTPException, match="exactly one"):
        _validate_clarification_answer(run, answer)


def test_single_choice_zero_with_free_text_allowed_accepts_free_text() -> None:
    run = _run_with_pending({
        "kind": "single_choice", "option_ids": ["a", "b"],
        "free_text_allowed": True,
    })
    answer = ClarificationAnswer(selected_option_ids=[], free_text="my custom answer")
    _validate_clarification_answer(run, answer)


def test_single_choice_rejects_selection_plus_free_text() -> None:
    run = _run_with_pending({
        "kind": "single_choice", "option_ids": ["a", "b"],
        "free_text_allowed": True,
    })
    answer = ClarificationAnswer(selected_option_ids=["a"], free_text="my custom answer")
    with pytest.raises(HTTPException, match="not both"):
        _validate_clarification_answer(run, answer)


def test_single_choice_zero_without_free_text_rejects() -> None:
    run = _run_with_pending({
        "kind": "single_choice", "option_ids": ["a", "b"],
        "free_text_allowed": False,
    })
    answer = ClarificationAnswer(selected_option_ids=[], free_text=None)
    with pytest.raises(HTTPException):
        _validate_clarification_answer(run, answer)


def test_multi_choice_respects_min_selections() -> None:
    run = _run_with_pending({
        "kind": "multi_choice", "option_ids": ["a", "b", "c"],
        "free_text_allowed": False,
        "validation": {"min_selections": 2},
    })
    answer = ClarificationAnswer(selected_option_ids=["a"], free_text=None)
    with pytest.raises(HTTPException, match="at least 2"):
        _validate_clarification_answer(run, answer)


def test_multi_choice_respects_max_selections() -> None:
    run = _run_with_pending({
        "kind": "multi_choice", "option_ids": ["a", "b", "c"],
        "free_text_allowed": False,
        "validation": {"min_selections": 1, "max_selections": 2},
    })
    answer = ClarificationAnswer(selected_option_ids=["a", "b", "c"], free_text=None)
    with pytest.raises(HTTPException, match="at most 2"):
        _validate_clarification_answer(run, answer)


def test_free_text_requires_non_empty() -> None:
    run = _run_with_pending({
        "kind": "free_text", "option_ids": [], "free_text_allowed": True,
    })
    answer = ClarificationAnswer(selected_option_ids=[], free_text="   ")
    with pytest.raises(HTTPException, match="non-empty"):
        _validate_clarification_answer(run, answer)


def test_free_text_accepts_real_text() -> None:
    run = _run_with_pending({
        "kind": "free_text", "option_ids": [], "free_text_allowed": True,
    })
    answer = ClarificationAnswer(
        selected_option_ids=[], free_text="vaibhav25006@iiitd.ac.in",
    )
    _validate_clarification_answer(run, answer)


def test_confirm_danger_requires_explicit_confirm_option() -> None:
    run = _run_with_pending({
        "kind": "confirm_danger",
        "option_ids": ["confirm", "cancel"],
        "free_text_allowed": False,
    })
    # User selects 'cancel' → must reject (no explicit confirm)
    answer = ClarificationAnswer(selected_option_ids=["cancel"], free_text=None)
    with pytest.raises(HTTPException, match="explicit selection"):
        _validate_clarification_answer(run, answer)


def test_confirm_danger_accepts_explicit_confirm() -> None:
    run = _run_with_pending({
        "kind": "confirm_danger",
        "option_ids": ["confirm", "cancel"],
        "free_text_allowed": False,
    })
    answer = ClarificationAnswer(selected_option_ids=["confirm"], free_text=None)
    _validate_clarification_answer(run, answer)


# ---------------------------------------------------------------------------
# Legacy fallback: runs from before this fix have no metadata
# ---------------------------------------------------------------------------


def test_missing_metadata_permits_legacy_runs() -> None:
    """A planner_run from before this fix has no pending_clarification
    block — validation must permit (the legacy contract). Future runs
    are validated."""
    legacy_run = {"id": "m1", "status": "interrupted_clarify", "metadata_json": None}
    answer = ClarificationAnswer(selected_option_ids=["whatever"], free_text=None)
    _validate_clarification_answer(legacy_run, answer)  # no exception


def test_malformed_present_metadata_rejected_with_409() -> None:
    run = {"id": "m1", "status": "interrupted_clarify", "metadata_json": "{not valid json"}
    answer = ClarificationAnswer(selected_option_ids=["whatever"], free_text=None)

    with pytest.raises(HTTPException) as exc_info:
        _validate_clarification_answer(run, answer)

    assert exc_info.value.status_code == 409
    assert "metadata is invalid" in exc_info.value.detail


def test_present_metadata_without_pending_block_rejected_with_409() -> None:
    run = {"id": "m1", "status": "interrupted_clarify", "metadata_json": json.dumps({"other": {}})}
    answer = ClarificationAnswer(selected_option_ids=["whatever"], free_text=None)

    with pytest.raises(HTTPException) as exc_info:
        _validate_clarification_answer(run, answer)

    assert exc_info.value.status_code == 409
    assert "metadata is missing" in exc_info.value.detail


def test_unknown_clarification_kind_rejected_with_409() -> None:
    run = _run_with_pending({
        "clarification_id": "clar_x",
        "kind": "mystery_choice",
        "option_ids": ["a"],
        "free_text_allowed": False,
    })
    answer = ClarificationAnswer(selected_option_ids=["a"], free_text=None)

    with pytest.raises(HTTPException) as exc_info:
        _validate_clarification_answer(run, answer)

    assert exc_info.value.status_code == 409
    assert "unknown kind" in exc_info.value.detail


def test_malformed_option_ids_rejected_with_409() -> None:
    run = _run_with_pending({
        "clarification_id": "clar_x",
        "kind": "single_choice",
        "option_ids": "not-a-list",
        "free_text_allowed": False,
    })
    answer = ClarificationAnswer(selected_option_ids=["a"], free_text=None)

    with pytest.raises(HTTPException) as exc_info:
        _validate_clarification_answer(run, answer)

    assert exc_info.value.status_code == 409
    assert "invalid option IDs" in exc_info.value.detail


def test_non_string_option_ids_rejected_with_409() -> None:
    run = _run_with_pending({
        "clarification_id": "clar_x",
        "kind": "single_choice",
        "option_ids": ["valid", 123],
        "free_text_allowed": False,
    })
    answer = ClarificationAnswer(selected_option_ids=["valid"], free_text=None)

    with pytest.raises(HTTPException) as exc_info:
        _validate_clarification_answer(run, answer)

    assert exc_info.value.status_code == 409
    assert "invalid option IDs" in exc_info.value.detail


def test_malformed_multi_choice_validation_rejected_with_409() -> None:
    run = _run_with_pending({
        "clarification_id": "clar_x",
        "kind": "multi_choice",
        "option_ids": ["a", "b"],
        "free_text_allowed": False,
        "validation": {"min_selections": "many"},
    })
    answer = ClarificationAnswer(selected_option_ids=["a"], free_text=None)

    with pytest.raises(HTTPException) as exc_info:
        _validate_clarification_answer(run, answer)

    assert exc_info.value.status_code == 409
    assert "metadata is invalid" in exc_info.value.detail
