from __future__ import annotations

from contextlib import contextmanager

import pytest

import backend.chat_engine as chat_engine_module
from backend.chat_engine import _build_system_instruction, _estimate_tokens, _render_memory_snapshot, remember_fact
from backend.persistence.db import (
    MEMORY_MAX_ENTRIES_PER_USER,
    MEMORY_MAX_KEY_CHARS,
    MEMORY_MAX_VALUE_CHARS,
    connect,
    count_memory_entries,
    delete_memory_entry,
    get_memory_entry,
    get_user_preferences,
    initialize_database,
    list_memory_entries,
    upsert_memory_entry,
    upsert_user_preferences,
)


def _create_test_user(user_id: str, email: str) -> None:
    initialize_database()
    with connect() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO users (id, google_sub, email, created_at) VALUES (?, ?, ?, ?)",
            (user_id, f"sub_{user_id}", email, "2026-05-17T00:00:00Z"),
        )
        connection.commit()


def _purge(user_id: str) -> None:
    with connect() as connection:
        connection.execute("DELETE FROM shared_memory WHERE user_id = ?", (user_id,))
        connection.execute("DELETE FROM user_preferences WHERE user_id = ?", (user_id,))
        connection.execute("DELETE FROM users WHERE id = ?", (user_id,))
        connection.commit()


# ---------------------------------------------------------------------------
# Cap enforcement
# ---------------------------------------------------------------------------


def test_memory_cap_evicts_oldest_unpinned_when_full() -> None:
    uid = "p6_cap_evict"
    _create_test_user(uid, f"{uid}@test.local")
    try:
        # Pin one entry up front; it must survive the eviction storm.
        upsert_memory_entry(user_id=uid, key="anchor", value="never evict me", pinned=True)
        # Fill the rest of the cap with unpinned entries.
        for i in range(MEMORY_MAX_ENTRIES_PER_USER - 1):
            upsert_memory_entry(user_id=uid, key=f"u{i}", value=f"v{i}")
        assert count_memory_entries(uid) == MEMORY_MAX_ENTRIES_PER_USER

        # Adding one more should evict u0 (the oldest unpinned) and keep us at the cap.
        upsert_memory_entry(user_id=uid, key="overflow", value="boom")
        assert count_memory_entries(uid) == MEMORY_MAX_ENTRIES_PER_USER
        assert get_memory_entry(uid, "u0") is None
        assert get_memory_entry(uid, "anchor") is not None
        assert get_memory_entry(uid, "overflow") is not None
    finally:
        _purge(uid)


def test_memory_cap_refuses_when_everything_is_pinned() -> None:
    uid = "p6_cap_all_pinned"
    _create_test_user(uid, f"{uid}@test.local")
    try:
        for i in range(MEMORY_MAX_ENTRIES_PER_USER):
            upsert_memory_entry(user_id=uid, key=f"p{i}", value=f"v{i}", pinned=True)
        with pytest.raises(ValueError, match="all entries are pinned"):
            upsert_memory_entry(user_id=uid, key="overflow", value="boom")
    finally:
        _purge(uid)


def test_memory_value_length_validation() -> None:
    uid = "p6_validation"
    _create_test_user(uid, f"{uid}@test.local")
    try:
        with pytest.raises(ValueError, match="key cannot be empty"):
            upsert_memory_entry(user_id=uid, key="   ", value="v")
        with pytest.raises(ValueError, match="key exceeds"):
            upsert_memory_entry(user_id=uid, key="x" * (MEMORY_MAX_KEY_CHARS + 1), value="v")
        with pytest.raises(ValueError, match="value exceeds"):
            upsert_memory_entry(user_id=uid, key="k", value="v" * (MEMORY_MAX_VALUE_CHARS + 1))
        with pytest.raises(ValueError, match="source must be"):
            upsert_memory_entry(user_id=uid, key="k", value="v", source="bogus")  # type: ignore[arg-type]
    finally:
        _purge(uid)


# ---------------------------------------------------------------------------
# Per-user isolation
# ---------------------------------------------------------------------------


def test_memory_does_not_leak_across_users() -> None:
    user_a = "p6_iso_a"
    user_b = "p6_iso_b"
    _create_test_user(user_a, "a@test.local")
    _create_test_user(user_b, "b@test.local")
    try:
        upsert_memory_entry(user_id=user_a, key="secret", value="A's secret")
        upsert_memory_entry(user_id=user_b, key="secret", value="B's secret")

        a_view = list_memory_entries(user_a)
        b_view = list_memory_entries(user_b)
        assert {r["value"] for r in a_view} == {"A's secret"}
        assert {r["value"] for r in b_view} == {"B's secret"}

        # Deleting A's entry must not touch B's.
        delete_memory_entry(user_a, "secret")
        assert get_memory_entry(user_a, "secret") is None
        assert get_memory_entry(user_b, "secret") is not None
    finally:
        _purge(user_a)
        _purge(user_b)


def test_preferences_isolated_per_user() -> None:
    user_a = "p6_pref_a"
    user_b = "p6_pref_b"
    _create_test_user(user_a, "a@test.local")
    _create_test_user(user_b, "b@test.local")
    try:
        upsert_user_preferences(
            user_id=user_a,
            preferred_meeting_duration_minutes=45,
            preferred_hour_start=10,
            preferred_hour_end=19,
            default_timezone="Asia/Kolkata",
            response_style="concise",
        )
        # B has no preferences yet.
        assert get_user_preferences(user_b) is None
        a_prefs = get_user_preferences(user_a)
        assert int(a_prefs["preferred_meeting_duration_minutes"]) == 45
        assert str(a_prefs["default_timezone"]) == "Asia/Kolkata"
    finally:
        _purge(user_a)
        _purge(user_b)


# ---------------------------------------------------------------------------
# Snapshot rendering + budget
# ---------------------------------------------------------------------------


def test_snapshot_respects_token_budget_and_keeps_pinned() -> None:
    uid = "p6_snap_budget"
    _create_test_user(uid, f"{uid}@test.local")
    try:
        upsert_memory_entry(user_id=uid, key="pinned_anchor", value="this is the pinned fact", pinned=True)
        for i in range(50):
            upsert_memory_entry(user_id=uid, key=f"f{i}", value=f"unpinned fact number {i} with padding to consume tokens")
        snapshot = _render_memory_snapshot(uid, budget_tokens=200)
        # Pinned entry must survive.
        assert "pinned_anchor:" in snapshot
        # The omission notice should appear since we overshot the budget.
        assert "additional unpinned entries omitted" in snapshot
        # Estimated tokens should be close to the budget (allow some slack for the omission line).
        assert _estimate_tokens(snapshot) < 280
    finally:
        _purge(uid)


def test_snapshot_with_no_memory_just_includes_preferences() -> None:
    uid = "p6_snap_no_memory"
    _create_test_user(uid, f"{uid}@test.local")
    try:
        snapshot = _render_memory_snapshot(uid)
        assert "USER PREFERENCES:" in snapshot
        assert "(none set" in snapshot  # falls back to defaults notice
        assert "REMEMBERED FACTS" not in snapshot
    finally:
        _purge(uid)


def test_system_instruction_injects_snapshot_when_user_id_supplied() -> None:
    uid = "p6_sysprompt"
    _create_test_user(uid, f"{uid}@test.local")
    try:
        upsert_memory_entry(user_id=uid, key="course_fcs", value="Foundations of Computer Security", pinned=True)
        with_id = _build_system_instruction("u@test.local", ["email"], user_id=uid)
        without_id = _build_system_instruction("u@test.local", ["email"])

        assert "--- USER CONTEXT" in with_id
        assert "course_fcs:" in with_id
        assert "--- USER CONTEXT" not in without_id  # no snapshot block without user_id
        # Memory rules are present in both cases — they teach the model how to behave
        # whether or not a snapshot rides along.
        assert "Memory rules:" in with_id
        assert "Memory rules:" in without_id
    finally:
        _purge(uid)


# ---------------------------------------------------------------------------
# remember_fact tool integration
# ---------------------------------------------------------------------------


def test_remember_fact_writes_with_llm_source() -> None:
    uid = "p6_remember_ok"
    _create_test_user(uid, f"{uid}@test.local")
    try:
        execution = remember_fact(user_id=uid, key="my_name", value="Yash", pinned=False)
        assert execution.exit_code == 0
        assert execution.tool == "remember"
        row = get_memory_entry(uid, "my_name")
        assert row is not None
        assert row["source"] == "llm"
        assert row["value"] == "Yash"
    finally:
        _purge(uid)


def test_remember_fact_trace_argv_excludes_memory_key_and_value(monkeypatch: pytest.MonkeyPatch) -> None:
    uid = "p6_remember_trace"
    sensitive_key = "passport_number_for_vaibhav"
    sensitive_value = "A1234567"
    captured: dict = {}

    class _Span:
        def __init__(self) -> None:
            self.metadata = {}

    @contextmanager
    def fake_tool_span(**kwargs):
        captured.update(kwargs)
        yield _Span()

    monkeypatch.setattr(chat_engine_module, "tool_span", fake_tool_span)
    _create_test_user(uid, f"{uid}@test.local")
    try:
        execution = remember_fact(
            user_id=uid,
            key=sensitive_key,
            value=sensitive_value,
            pinned=True,
        )

        assert execution.exit_code == 0
        assert sensitive_key not in captured["argv"]
        assert sensitive_value not in captured["argv"]
        assert captured["metadata"] == {"pinned": True, "key_len": len(sensitive_key)}
    finally:
        _purge(uid)


def test_remember_fact_surfaces_validation_as_tool_error() -> None:
    uid = "p6_remember_fail"
    _create_test_user(uid, f"{uid}@test.local")
    try:
        execution = remember_fact(user_id=uid, key="x" * 300, value="v")
        assert execution.exit_code != 0
        assert isinstance(execution.result_json, dict)
        assert "exceeds" in str(execution.result_json.get("error", ""))
    finally:
        _purge(uid)
