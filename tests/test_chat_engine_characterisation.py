"""Characterisation tests pinning down chat_engine behaviour before the phase 4b split.

These tests deliberately import from `backend.chat_engine` — the current monolithic
location. After phase 4b moves these helpers into core/, llm/, and services/
modules, the imports in this file get rewritten and the assertions must still
pass. That is how we know the split preserved behaviour.

Scope: pure helpers and dataclasses. Network / DB / subprocess paths are out of
scope — those are exercised by test_chat_m6.py and test_memory_p6.py already.
"""

from __future__ import annotations

import pytest

from backend.chat_engine import (
    DESTRUCTIVE_VERBS,
    MUTATION_VERBS,
    READ_ONLY_VERBS,
    LLMFunctionCallRequest,
    LLMResponse,
    ToolExecution,
    TurnResult,
    _apply_signature_and_attribution,
    _argv_operation,
    _argv_risk_class,
    _calendar_zoneinfo,
    _display_name_from_email,
    _estimate_tokens,
    _format_calendar_event_window,
    _function_declarations,
    _parse_view_context,
    _plain_text_signature,
    _read_only_argv,
    _reply_subject,
    _shorten_for_prompt,
    _strip_footer_components,
    _strip_html_email,
)


# -- Public symbol surface -----------------------------------------------------


def test_public_api_surface_importable():
    """The functions/classes that backend/api/ modules import from chat_engine
    must remain importable. The split must preserve these names at the same
    public path (re-exports if necessary)."""
    from backend.chat_engine import (
        TurnResult,
        build_confirmation_argv,
        confirmation_cancel_message,
        confirmation_resolution_message,
        execute_confirmed_mutation,
        gws_exec,
        handle_chat_turn,
        remember_fact,
    )

    assert callable(handle_chat_turn)
    assert callable(gws_exec)
    assert callable(remember_fact)
    assert callable(execute_confirmed_mutation)
    assert callable(build_confirmation_argv)
    assert callable(confirmation_cancel_message)
    assert callable(confirmation_resolution_message)
    assert TurnResult.__dataclass_fields__  # is a dataclass


def test_dataclasses_shape_unchanged():
    """TurnResult / ToolExecution / LLMResponse fields are part of the contract."""
    turn = TurnResult(assistant_content="hi", tool_calls=[])
    assert turn.assistant_content == "hi"
    assert turn.tool_calls == []
    assert turn.pending_confirmation is None
    assert turn.metadata is None

    response = LLMResponse()
    assert response.text == ""
    assert response.function_calls == []

    call = LLMFunctionCallRequest(id="x", name="gws_exec")
    assert call.args == {}


# -- PR-2 #7: ToolExecution.id -------------------------------------------------


def test_tool_execution_has_auto_generated_id():
    """Every ToolExecution gets a uuid4 id at construction time, so
    callers (chat dispatcher, planner, tests) don't need to pass one
    explicitly. R2's present_table validator (PR-2 #12) cites this id."""
    a = ToolExecution(tool="gws_exec", argv=["x", "list"], result_json={}, exit_code=0, duration_ms=1)
    b = ToolExecution(tool="gws_exec", argv=["x", "list"], result_json={}, exit_code=0, duration_ms=1)
    assert isinstance(a.id, str) and len(a.id) >= 16
    assert a.id != b.id  # uniqueness


def test_tool_execution_id_can_be_overridden():
    """Tests and replay fixtures that need a stable id can pass one."""
    call = ToolExecution(
        tool="gws_exec",
        argv=["x", "list"],
        result_json={},
        exit_code=0,
        duration_ms=1,
        id="known-id",
    )
    assert call.id == "known-id"


# -- Verb-set classification ---------------------------------------------------


def test_verb_sets_are_disjoint():
    assert READ_ONLY_VERBS.isdisjoint(MUTATION_VERBS)
    assert READ_ONLY_VERBS.isdisjoint(DESTRUCTIVE_VERBS)
    assert MUTATION_VERBS.isdisjoint(DESTRUCTIVE_VERBS)


@pytest.mark.parametrize(
    "argv, expected_verb",
    [
        (["gmail", "messages", "list"], "list"),
        (["calendar", "events", "get", "--id", "x"], "get"),
        (["drive", "files", "download"], "download"),
        (["gmail", "messages", "send"], "send"),
        (["calendar", "events", "create"], "create"),
        (["drive", "files", "delete"], "delete"),
        (["calendar", "events", "cancel"], "cancel"),
        (["nothing", "useful", "here"], None),
    ],
)
def test_argv_operation_extracts_verb(argv, expected_verb):
    assert _argv_operation(argv) == expected_verb


def test_argv_operation_handles_camelcase_fragments():
    # Verb embedded in mixed-case token like "listMessages"
    assert _argv_operation(["gmail", "listMessages"]) == "list"


def test_argv_operation_strips_leading_plus():
    assert _argv_operation(["gmail", "+send"]) == "send"


def test_argv_operation_stops_at_flag():
    assert _argv_operation(["--get", "thing"]) is None


@pytest.mark.parametrize(
    "argv, expected",
    [
        (["gmail", "list"], "read_only"),
        (["calendar", "get"], "read_only"),
        (["gmail", "send"], "mutation"),
        (["calendar", "create"], "mutation"),
        (["gmail", "delete"], "destructive"),
        (["calendar", "cancel"], "destructive"),
        (["whatever"], "mutation"),  # unknown defaults to mutation (safe side)
    ],
)
def test_argv_risk_class(argv, expected):
    assert _argv_risk_class(argv) == expected


@pytest.mark.parametrize(
    "argv, expected",
    [
        (["gmail", "list"], True),
        (["gmail", "send"], False),
        (["whatever"], False),
    ],
)
def test_read_only_argv(argv, expected):
    assert _read_only_argv(argv) is expected


# -- tool_grounded flag (R1 precondition signal) -------------------------------


def _exec(argv, exit_code=0):
    return ToolExecution(tool="gws_exec", argv=argv, result_json={}, exit_code=exit_code, duration_ms=1)


def test_compute_tool_grounded_empty_list_is_false():
    from backend.chat_engine import compute_tool_grounded

    assert compute_tool_grounded([]) is False


def test_compute_tool_grounded_single_read_only_success_is_true():
    from backend.chat_engine import compute_tool_grounded

    assert compute_tool_grounded([_exec(["classroom", "courses", "list"])]) is True


def test_compute_tool_grounded_read_only_with_failed_exit_is_false():
    from backend.chat_engine import compute_tool_grounded

    assert compute_tool_grounded([_exec(["classroom", "courses", "list"], exit_code=2)]) is False


def test_compute_tool_grounded_mutation_call_is_false():
    from backend.chat_engine import compute_tool_grounded

    assert compute_tool_grounded([_exec(["gmail", "messages", "send"])]) is False


def test_compute_tool_grounded_destructive_call_is_false():
    from backend.chat_engine import compute_tool_grounded

    assert compute_tool_grounded([_exec(["gmail", "messages", "delete"])]) is False


def test_compute_tool_grounded_mixed_read_and_mutation_is_true():
    """A turn that reads data and also prepares a mutation still counts."""
    from backend.chat_engine import compute_tool_grounded

    calls = [_exec(["gmail", "messages", "send"]), _exec(["calendar", "events", "list"])]
    assert compute_tool_grounded(calls) is True


def test_compute_tool_grounded_empty_argv_is_false():
    """Defensive: helper tools like remember have a non-workspace argv shape."""
    from backend.chat_engine import compute_tool_grounded

    assert compute_tool_grounded([ToolExecution(tool="remember", argv=[], result_json={"ok": True}, exit_code=0, duration_ms=1)]) is False


def test_compute_tool_grounded_gws_help_is_false():
    """gws_help fetches documentation, not user data. Even though its stored
    argv may tail in a read-only verb (e.g. ['gmail','users','messages','get']),
    the tool name is gws_help, not gws_exec, so it is excluded from the
    SOURCE_DATA_TOOLS set and must not trigger the flag."""
    from backend.chat_engine import compute_tool_grounded

    call = ToolExecution(tool="gws_help", argv=["gmail", "users", "messages", "get"], result_json={"text": "..."}, exit_code=0, duration_ms=1)
    assert compute_tool_grounded([call]) is False


def test_compute_tool_grounded_gws_schema_is_false():
    """Same reasoning as gws_help: schema lookups are documentation, not source data."""
    from backend.chat_engine import compute_tool_grounded

    call = ToolExecution(tool="gws_schema", argv=["classroom.courses.list"], result_json={}, exit_code=0, duration_ms=1)
    assert compute_tool_grounded([call]) is False


# -- A3: truncation hard-stop --------------------------------------------------


def test_tool_payload_for_model_passes_small_payloads_through():
    """Below the truncation threshold the payload is sent intact."""
    from backend.chat_engine import _tool_payload_for_model

    call = ToolExecution(
        tool="gws_exec",
        argv=["classroom", "courses", "list"],
        result_json={"courses": [{"id": "abc", "name": "GRS"}]},
        exit_code=0,
        duration_ms=12,
    )
    payload = _tool_payload_for_model(call)
    assert payload["result"] == {"courses": [{"id": "abc", "name": "GRS"}]}
    assert "truncated" not in str(payload["result"])  # not a truncation shape


def test_tool_payload_for_model_surfaces_tool_call_id():
    """Review round 8: the payload sent back to the model MUST include the
    tool_call_id so present_table cells can cite a resolvable source.
    Without it, the model only knows its own function_call.id and the
    validator (keyed on ToolExecution.id) would reject every citation."""
    from backend.chat_engine import _tool_payload_for_model

    call = ToolExecution(
        tool="gws_compose",
        argv=["classroom", "grade_summary", "--course", "c1"],
        result_json={"coursework": []},
        exit_code=0,
        duration_ms=1,
        id="the-id-to-cite",
    )
    payload = _tool_payload_for_model(call)
    assert payload["tool_call_id"] == "the-id-to-cite"


def test_tool_payload_for_model_truncates_without_preview():
    """Above the threshold, the payload returned to the model carries
    `truncated: True` and an `instruction` to re-query but NO `preview`.
    The preview is what tempts the model to fabricate values past the cut
    (HALLUCINATION_MITIGATION_PLAN.md §5 A3)."""
    from backend.chat_engine import MAX_TOOL_RESULT_CHARS, _tool_payload_for_model

    huge_payload = {"items": [{"x": "value-" + str(i)} for i in range(MAX_TOOL_RESULT_CHARS)]}
    call = ToolExecution(
        tool="gws_exec",
        argv=["classroom", "courses", "courseWork", "studentSubmissions", "list"],
        result_json=huge_payload,
        exit_code=0,
        duration_ms=42,
    )
    payload = _tool_payload_for_model(call)
    result = payload["result"]
    assert isinstance(result, dict)
    assert result.get("truncated") is True
    assert "preview" not in result, (
        "Truncated payload must NOT include a preview — the preview is what "
        "tempts the model to fabricate cells past the cut."
    )
    assert "instruction" in result
    assert "forbidden" in result["instruction"].lower() or "narrower" in result["instruction"].lower()
    assert isinstance(result.get("original_length"), int) and result["original_length"] > 0


def test_tool_payload_for_model_gws_compose_uses_high_backstop():
    """A composer payload is bounded by its own per-resource caps, so it gets a
    far higher backstop than the per-call cap: it must pass through intact when
    past MAX_TOOL_RESULT_CHARS (truncating it re-introduced the 'list all my
    docs' loop-limit failure), but a pathological payload past
    MAX_COMPOSER_RESULT_CHARS is still truncated to guard context/latency."""
    from backend.chat_engine import (
        MAX_COMPOSER_RESULT_CHARS,
        MAX_TOOL_RESULT_CHARS,
        _tool_payload_for_model,
    )

    def _payload(result_json):
        call = ToolExecution(
            tool="gws_compose", argv=["drive", "files_list"],
            result_json=result_json, exit_code=0, duration_ms=42,
        )
        return _tool_payload_for_model(call)["result"]

    # Past the per-call cap but under the composer backstop → survives intact.
    ok = {"files": [{"id": "f1", "name": "x" * (MAX_TOOL_RESULT_CHARS + 100)}]}
    assert MAX_TOOL_RESULT_CHARS < len(ok["files"][0]["name"]) < MAX_COMPOSER_RESULT_CHARS
    res_ok = _payload(ok)
    assert res_ok is ok
    assert "truncated" not in res_ok

    # Past the composer backstop → still truncated to the stub.
    huge = {"files": [{"id": "f1", "name": "x" * (MAX_COMPOSER_RESULT_CHARS + 100)}]}
    res_huge = _payload(huge)
    assert res_huge.get("truncated") is True
    assert "preview" not in res_huge


# -- R1: verification-intent detector ------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("recheck", True),
        ("RECHECK!", True),
        ("can you re-check that?", True),
        ("Verify the grade for PA01", True),
        ("are you sure those are right?", True),
        ("Is that right", True),
        ("is that accurate?", True),
        ("double check please", True),
        ("Double-check please", True),
        ("check again", True),
        ("confirm the time", True),
        ("is that correct?", True),  # matches "that correct?"
        ("hello there", False),
        ("what are my marks", False),
        ("recheckEnabled flag", False),  # phrase inside identifier
        ("Conference is confirmed", False),  # "confirmed" ≠ "confirm"; lookahead rejects
        ("verifying things", False),  # "verifying" ≠ "verify"
        ("", False),
    ],
)
def test_is_verification_intent(text, expected):
    from backend.chat_engine import is_verification_intent

    assert is_verification_intent(text) is expected


# -- R1: prior-assistant tool-grounded inspector -------------------------------


def test_prior_assistant_tool_grounded_true():
    from backend.chat_engine import prior_assistant_was_tool_grounded

    history = [
        {"role": "user", "content": "marks?"},
        {"role": "assistant", "content": "table", "metadata_json": '{"tool_grounded": true}'},
        {"role": "user", "content": "recheck"},
    ]
    assert prior_assistant_was_tool_grounded(history) is True


def test_prior_assistant_tool_grounded_false_when_flag_absent():
    from backend.chat_engine import prior_assistant_was_tool_grounded

    history = [
        {"role": "user", "content": "marks?"},
        {"role": "assistant", "content": "table", "metadata_json": '{}'},
        {"role": "user", "content": "recheck"},
    ]
    assert prior_assistant_was_tool_grounded(history) is False


def test_prior_assistant_tool_grounded_false_when_no_prior_assistant():
    from backend.chat_engine import prior_assistant_was_tool_grounded

    history = [{"role": "user", "content": "first message"}]
    assert prior_assistant_was_tool_grounded(history) is False


def test_prior_assistant_tool_grounded_walks_backwards():
    """If the most recent assistant message lacks the flag but an earlier
    one had it, we only consult the MOST RECENT assistant message — older
    state is not what R1 needs."""
    from backend.chat_engine import prior_assistant_was_tool_grounded

    history = [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "first", "metadata_json": '{"tool_grounded": true}'},
        {"role": "user", "content": "casual"},
        {"role": "assistant", "content": "casual reply", "metadata_json": '{"tool_grounded": false}'},
        {"role": "user", "content": "recheck"},
    ]
    assert prior_assistant_was_tool_grounded(history) is False


def test_prior_assistant_tool_grounded_handles_dict_metadata():
    """Some callers pass already-parsed dicts (e.g. tests construct history
    in-memory); the helper must accept either form."""
    from backend.chat_engine import prior_assistant_was_tool_grounded

    history = [{"role": "assistant", "content": "x", "metadata_json": {"tool_grounded": True}}]
    assert prior_assistant_was_tool_grounded(history) is True


def test_prior_assistant_tool_grounded_handles_malformed_json():
    from backend.chat_engine import prior_assistant_was_tool_grounded

    history = [{"role": "assistant", "content": "x", "metadata_json": "{not json"}]
    assert prior_assistant_was_tool_grounded(history) is False


def test_tool_payload_for_model_truncation_carries_exit_code_and_argv():
    """The truncation shape is on `result` only; other top-level fields stay intact."""
    from backend.chat_engine import MAX_TOOL_RESULT_CHARS, _tool_payload_for_model

    huge_payload = {"items": ["x" * 100 for _ in range(MAX_TOOL_RESULT_CHARS)]}
    call = ToolExecution(
        tool="gws_exec",
        argv=["gmail", "users", "messages", "list"],
        result_json=huge_payload,
        exit_code=0,
        duration_ms=10,
    )
    payload = _tool_payload_for_model(call)
    assert payload["tool"] == "gws_exec"
    assert payload["argv"] == ["gmail", "users", "messages", "list"]
    assert payload["exit_code"] == 0
    assert payload["duration_ms"] == 10


# -- Function declarations schema ----------------------------------------------


def test_function_declarations_has_known_tools():
    declarations = _function_declarations()
    names = {decl["name"] for decl in declarations}
    # The LLM must always see these tool names. Adding new ones is fine,
    # but removing one is a contract break.
    assert "gws_exec" in names
    assert "gws_help" in names
    assert "gws_schema" in names
    assert "remember" in names


def test_function_declarations_have_schema_shape():
    declarations = _function_declarations()
    for decl in declarations:
        assert "name" in decl
        assert "description" in decl
        assert "parameters" in decl
        params = decl["parameters"]
        assert params.get("type") == "object"
        assert "properties" in params


# -- Token estimation ----------------------------------------------------------


def test_estimate_tokens_returns_positive_int_for_real_text():
    n = _estimate_tokens("hello world this is a longer string that should produce some tokens")
    assert isinstance(n, int)
    assert n > 0


def test_estimate_tokens_empty_string_is_zero_or_one():
    # Implementation detail allowed to be 0 OR a small constant for empty —
    # just pin that it's small and non-negative.
    n = _estimate_tokens("")
    assert isinstance(n, int)
    assert 0 <= n <= 2


def test_estimate_tokens_monotonic_with_length():
    short = _estimate_tokens("hello")
    long = _estimate_tokens("hello " * 200)
    assert long > short


# -- View context parsing ------------------------------------------------------


def test_parse_view_context_handles_none_and_empty():
    assert _parse_view_context(None) is None
    assert _parse_view_context("") is None


def test_parse_view_context_handles_dict():
    parsed = _parse_view_context({"active_service": "gmail", "selection": []})
    assert parsed == {"active_service": "gmail", "selection": []}


def test_parse_view_context_handles_json_string():
    parsed = _parse_view_context('{"active_service": "calendar"}')
    assert parsed == {"active_service": "calendar"}


def test_parse_view_context_handles_malformed_json():
    assert _parse_view_context("{not json") is None


# -- Email helpers -------------------------------------------------------------


def test_display_name_from_email():
    assert _display_name_from_email("john.doe@example.com") == "John Doe"
    assert _display_name_from_email("jane_smith@example.com") == "Jane Smith"
    assert _display_name_from_email("singleword@example.com") == "Singleword"
    assert _display_name_from_email("") == "The account owner"


def test_plain_text_signature_strips_html_and_normalises_whitespace():
    sig_html = "<p>Cheers,</p><br>John<br/>Engineer"
    plain = _plain_text_signature(sig_html)
    # Order of lines and content preserved; HTML stripped
    assert "Cheers," in plain
    assert "John" in plain
    assert "Engineer" in plain
    assert "<" not in plain
    assert ">" not in plain


def test_plain_text_signature_empty_input():
    assert _plain_text_signature("") == ""
    assert _plain_text_signature("   ") == ""


def test_apply_signature_and_attribution_adds_both():
    body = "Hello there."
    out = _apply_signature_and_attribution(body, "Cheers,\nJane", "Sent via Workspace Chat")
    assert "Hello there." in out
    assert "Cheers,\nJane" in out
    assert "Sent via Workspace Chat" in out
    # Signature divider added
    assert "--" in out


def test_apply_signature_skips_when_already_present():
    body = "Hello there.\n\n--\nCheers,\nJane"
    out = _apply_signature_and_attribution(body, "Cheers,\nJane", "")
    assert out.count("Cheers,\nJane") == 1


def test_strip_footer_components_removes_both():
    sig = "Cheers,\nJane"
    attribution = "Sent via Workspace Chat"
    body = f"Hello there.\n\n--\n{sig}\n\n{attribution}"
    stripped = _strip_footer_components(body, sig, attribution)
    assert "Hello there." in stripped
    assert sig not in stripped
    assert attribution not in stripped


def test_strip_html_email_extracts_text_only():
    html = "<p>Hello <b>world</b></p><br>second line"
    out = _strip_html_email(html)
    assert "Hello" in out
    assert "world" in out
    assert "second line" in out
    assert "<" not in out
    assert ">" not in out


def test_reply_subject_adds_re_prefix_when_missing():
    assert _reply_subject("Project update") == "Re: Project update"


def test_reply_subject_preserves_existing_re_prefix():
    assert _reply_subject("Re: Project update") == "Re: Project update"
    # Case-insensitive
    assert _reply_subject("RE: Project update") == "RE: Project update"


# -- Calendar helpers ----------------------------------------------------------


def test_calendar_zoneinfo_returns_zoneinfo_for_valid_zone():
    from zoneinfo import ZoneInfo

    zi = _calendar_zoneinfo("Asia/Kolkata")
    assert isinstance(zi, ZoneInfo)


def test_calendar_zoneinfo_handles_invalid_zone_gracefully():
    # Implementation falls back to a sensible default rather than raising.
    from zoneinfo import ZoneInfo

    zi = _calendar_zoneinfo("Not/A/Real/Zone")
    assert isinstance(zi, ZoneInfo)


def test_format_calendar_event_window_all_day():
    out = _format_calendar_event_window("2026-05-22", "2026-05-23", True)
    assert isinstance(out, str)
    assert out  # non-empty


def test_format_calendar_event_window_timed():
    out = _format_calendar_event_window(
        "2026-05-22T10:00:00+05:30", "2026-05-22T11:00:00+05:30", False
    )
    assert isinstance(out, str)
    assert out


# -- Prompt-shortening helper --------------------------------------------------


def test_shorten_for_prompt_below_limit_returns_unchanged():
    assert _shorten_for_prompt("hello", limit=180) == "hello"


def test_shorten_for_prompt_truncates_with_ellipsis():
    long = "x" * 500
    out = _shorten_for_prompt(long, limit=20)
    assert len(out) == 20
    assert out.endswith("...")
