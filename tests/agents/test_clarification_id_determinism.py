"""Fix-5 test: clarification_id must be deterministic across replays.

Codex #5. LangGraph re-runs the interrupted node from the top on resume.
If clarify() generated the id via uuid.uuid4() before interrupt(), the
re-run would produce a different id from what was originally surfaced
to the user — scratchpad would record an id different from the one
the user actually answered against.
"""

from __future__ import annotations

import pytest

from backend.agents.planner_graph import Ambiguity, clarify


class _InterruptSentinel(Exception):
    """interrupt() raises GraphInterrupt internally; we substitute a
    sentinel so we can capture the payload without actually pausing
    the graph."""
    def __init__(self, payload: dict) -> None:
        self.payload = payload


@pytest.fixture
def fake_interrupt(monkeypatch: pytest.MonkeyPatch):
    """Replace langgraph.types.interrupt with a sentinel that raises.
    The clarify node calls interrupt() with the payload we want to test."""
    import langgraph.types

    def _interrupt(payload):
        raise _InterruptSentinel(payload)

    monkeypatch.setattr(langgraph.types, "interrupt", _interrupt)
    return _interrupt


def _run_clarify(state):
    try:
        return clarify(state)  # type: ignore[arg-type]
    except _InterruptSentinel as exc:
        return exc.payload


def test_clarification_id_is_stable_across_runs(fake_interrupt) -> None:
    """Two runs of clarify() with identical state must produce the same id.
    This is the load-bearing replay-safety property: when LangGraph
    re-runs the node on resume, the id must match what was surfaced
    originally."""
    state = {
        "user_message_id": "msg_xyz",
        "ambiguities": [Ambiguity(ambiguity_id="a1", summary="Which one?")],
    }
    payload1 = _run_clarify(state)
    payload2 = _run_clarify(state)
    assert payload1["clarification_id"] == payload2["clarification_id"]
    # Sanity: looks like our deterministic format
    assert payload1["clarification_id"].startswith("clar_")
    assert len(payload1["clarification_id"]) == len("clar_") + 16


def test_clarification_id_differs_per_message(fake_interrupt) -> None:
    """Different planner runs (different user_message_id) → different ids."""
    state1 = {
        "user_message_id": "msg_A",
        "ambiguities": [Ambiguity(ambiguity_id="a1", summary="Q")],
    }
    state2 = {
        "user_message_id": "msg_B",
        "ambiguities": [Ambiguity(ambiguity_id="a1", summary="Q")],
    }
    assert _run_clarify(state1)["clarification_id"] != _run_clarify(state2)["clarification_id"]


def test_clarification_id_differs_per_ambiguity(fake_interrupt) -> None:
    """Different ambiguities within the same run → different ids."""
    state1 = {
        "user_message_id": "msg_X",
        "ambiguities": [Ambiguity(ambiguity_id="a1", summary="First")],
    }
    state2 = {
        "user_message_id": "msg_X",
        "ambiguities": [Ambiguity(ambiguity_id="a2", summary="Second")],
    }
    assert _run_clarify(state1)["clarification_id"] != _run_clarify(state2)["clarification_id"]


def test_clarification_id_differs_per_sequence_position(fake_interrupt) -> None:
    """Same run, same ambiguity_id, but the SECOND time it surfaces
    (in a chain of clarifications) must produce a distinct id. We model
    'how many clarifications have been answered so far' via the
    scratchpad."""
    state_first = {
        "user_message_id": "msg_X",
        "ambiguities": [Ambiguity(ambiguity_id="a1", summary="Q")],
        "scratchpad": {"clarification_answers": []},
    }
    state_after_first_answer = {
        "user_message_id": "msg_X",
        "ambiguities": [Ambiguity(ambiguity_id="a1", summary="Q")],  # same id, hypothetically asked again
        "scratchpad": {"clarification_answers": [{"clarification_id": "x", "answer": "y"}]},
    }
    assert _run_clarify(state_first)["clarification_id"] != _run_clarify(state_after_first_answer)["clarification_id"]


def test_no_ambiguities_returns_early(fake_interrupt) -> None:
    """Defensive case: clarify called with empty ambiguities list returns
    a no-op state update without raising or interrupting."""
    state = {"user_message_id": "msg_X", "ambiguities": []}
    # Should NOT raise — bypass without interrupt
    result = clarify(state)  # type: ignore[arg-type]
    assert result == {"pending_clarification_id": None}
