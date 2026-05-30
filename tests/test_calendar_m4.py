from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from backend import chat_engine as ce


def _tool(result_json: object, *, argv: list[str] | None = None, exit_code: int = 0) -> ce.ToolExecution:
    return ce.ToolExecution(
        tool="gws_exec",
        argv=argv or ["calendar", "freebusy", "query"],
        result_json=result_json,
        exit_code=exit_code,
        duration_ms=1,
    )


def test_meeting_invite_uses_previous_calendar_person_for_pronoun() -> None:
    history = [
        {
            "role": "user",
            "content": "check vaibhav's calendar and let me know when is he free for meeting today?",
        }
    ]

    intent = ce._meeting_invite_intent("send him a meeting invite 4pm to 5pm", conversation_history=history)

    assert intent is not None
    assert intent.recipient == "vaibhav"
    assert intent.start_at.hour == 16
    assert intent.end_at.hour == 17
    assert intent.start_at.tzinfo == ZoneInfo("Asia/Kolkata")


def test_meeting_invite_uses_selected_contact_for_pronoun_and_for_time_phrase() -> None:
    history = [
        {
            "role": "user",
            "content": "check vaibhav's calendar and let me know when is he free for meeting today?",
        },
        {
            "role": "assistant",
            "content": (
                'I found multiple matches for "vaibhav". Which one should I check?\n\n'
                "- Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>"
            ),
        },
        {"role": "user", "content": "- Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>"},
    ]

    intent = ce._meeting_invite_intent(
        "ohkay. send him a meeting invite for 4 pm to 5 pm",
        conversation_history=history,
    )

    assert intent is not None
    assert intent.recipient == "Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>"
    assert intent.start_at.hour == 16
    assert intent.end_at.hour == 17
    assert intent.start_at.utcoffset() == timedelta(hours=5, minutes=30)


def test_followup_meeting_invite_reuses_previous_availability_window(monkeypatch: pytest.MonkeyPatch) -> None:
    email = "vaibhav25006@iiitd.ac.in"
    history = [
        {
            "role": "user",
            "content": "check vaibhav tripathi's calendar and let me know is he free for meeting today 11 pm to 11:30 pm?",
        }
    ]

    monkeypatch.setattr(ce, "_lookup_recipient_matches", lambda user_id, recipient: ([("Vaibhav Tripathi", email)], []))
    monkeypatch.setattr(
        ce,
        "_calendar_freebusy_query",
        lambda user_id, *, calendar_ids, start_at, end_at, time_zone=None: _tool({"calendars": {email: {"busy": []}}}),
    )

    result = ce._handle_mutation_turn(
        user_id="user-1",
        user_message="send him a meeting invite for mutton party",
        conversation_history=history,
    )

    assert result is not None
    assert result.pending_confirmation is not None
    assert result.pending_confirmation["preview"]["to"] == [email]
    assert result.pending_confirmation["preview"]["subject"] == "Mutton Party"
    assert result.pending_confirmation["preview"]["start"].endswith("23:00:00+05:30")
    assert result.pending_confirmation["preview"]["end"].endswith("23:30:00+05:30")


def test_calendar_availability_intent_extracts_implicit_free_query() -> None:
    intent = ce._calendar_availability_intent(
        "check vaibhav's calendar and let me know when is he free for meeting today?",
        conversation_history=[],
    )

    assert intent is not None
    assert intent.recipient == "vaibhav"
    assert intent.start_at is None
    assert intent.day_token == "today"


def test_calendar_availability_selection_continues_previous_ambiguous_query() -> None:
    history = [
        {
            "role": "user",
            "content": "check vaibhav's calendar and let me know when is he free for meeting today?",
        },
        {
            "role": "assistant",
            "content": (
                'I found multiple matches for "vaibhav". Which one should I check?\n\n'
                "- Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>"
            ),
        },
        {"role": "user", "content": "- Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>"},
    ]

    intent = ce._calendar_availability_intent(
        "- Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>",
        conversation_history=history,
    )

    assert intent is not None
    assert intent.recipient == "Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>"
    assert intent.start_at is None
    assert intent.day_token == "today"


def test_calendar_availability_selected_contact_checks_freebusy(monkeypatch: pytest.MonkeyPatch) -> None:
    start_at = datetime(2026, 5, 11, 9, 0, tzinfo=timezone.utc)
    end_at = datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc)
    email = "vaibhav25006@iiitd.ac.in"
    history = [
        {
            "role": "user",
            "content": "check vaibhav's calendar and let me know when is he free for meeting today?",
        },
        {"role": "assistant", "content": 'I found multiple matches for "vaibhav". Which one should I check?'},
        {"role": "user", "content": "- Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>"},
    ]

    monkeypatch.setattr(ce, "_default_availability_window", lambda day_token: (start_at, end_at))
    monkeypatch.setattr(
        ce,
        "_calendar_freebusy_query",
        lambda user_id, *, calendar_ids, start_at, end_at, time_zone=None: _tool({"calendars": {email: {"busy": []}}}),
    )

    result = ce._handle_calendar_availability_turn(
        user_id="user-1",
        user_message="- Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>",
        conversation_history=history,
    )

    assert result is not None
    assert "Vaibhav Tripathi appears free today" in result.assistant_content
    assert result.tool_calls[0].argv == ["calendar", "freebusy", "query"]


def test_calendar_invite_is_prepared_only_after_freebusy_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    start_at = datetime(2026, 5, 11, 16, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    end_at = start_at + timedelta(hours=1)
    email = "deepankar@example.com"

    monkeypatch.setattr(ce, "_lookup_recipient_matches", lambda user_id, recipient: ([("Deepankar", email)], []))
    monkeypatch.setattr(
        ce,
        "_calendar_freebusy_query",
        lambda user_id, *, calendar_ids, start_at, end_at, time_zone=None: _tool({"calendars": {email: {"busy": []}}}),
    )

    preparation = ce._prepare_calendar_invite_confirmation(
        user_id="user-1",
        recipient="deepankar",
        start_at=start_at,
        end_at=end_at,
    )

    assert preparation.confirmation is not None
    assert preparation.confirmation["preview"]["to"] == [email]
    assert preparation.confirmation["preview"]["availability_checked"] is True
    assert preparation.confirmation["preview"]["time_zone"] == "Asia/Kolkata"
    assert preparation.confirmation["argv"][:3] == ["calendar", "events", "insert"]


def test_calendar_invite_argv_uses_ist_time_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    start_at = datetime(2026, 5, 11, 16, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    end_at = start_at + timedelta(hours=1)
    email = "deepankar@example.com"
    preview = ce._calendar_invite_preview(
        recipient_hint="deepankar",
        to=[email],
        subject="Meeting with Deepankar",
        summary="Review this Calendar invite.",
        start=start_at.isoformat(),
        end=end_at.isoformat(),
        when_label=ce._format_calendar_event_window(start_at.isoformat(), end_at.isoformat(), False),
        grounded=[email],
    )

    monkeypatch.setattr(
        ce,
        "_calendar_freebusy_query",
        lambda user_id, *, calendar_ids, start_at, end_at, time_zone=None: _tool({"calendars": {email: {"busy": []}}}),
    )

    argv = ce.build_confirmation_argv(preview, user_id="user-1")
    event_body = json.loads(argv[argv.index("--json") + 1])

    assert event_body["start"] == {"dateTime": "2026-05-11T16:00:00+05:30", "timeZone": "Asia/Kolkata"}
    assert event_body["end"] == {"dateTime": "2026-05-11T17:00:00+05:30", "timeZone": "Asia/Kolkata"}


def test_calendar_invite_is_blocked_when_attendee_is_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    start_at = datetime(2026, 5, 11, 16, 0, tzinfo=timezone.utc)
    end_at = start_at + timedelta(hours=1)
    email = "deepankar@example.com"
    busy_start = start_at + timedelta(minutes=15)
    busy_end = start_at + timedelta(minutes=45)

    monkeypatch.setattr(ce, "_lookup_recipient_matches", lambda user_id, recipient: ([("Deepankar", email)], []))
    monkeypatch.setattr(
        ce,
        "_calendar_freebusy_query",
        lambda user_id, *, calendar_ids, start_at, end_at, time_zone=None: _tool(
            {
                "calendars": {
                    email: {
                        "busy": [
                            {
                                "start": ce._rfc3339(busy_start),
                                "end": ce._rfc3339(busy_end),
                            }
                        ]
                    }
                }
            }
        ),
    )

    preparation = ce._prepare_calendar_invite_confirmation(
        user_id="user-1",
        recipient="deepankar",
        start_at=start_at,
        end_at=end_at,
    )

    assert preparation.confirmation is None
    assert "busy" in preparation.assistant_content.lower()
    assert "did not prepare" in preparation.assistant_content.lower()


def test_calendar_invite_ambiguity_does_not_run_freebusy(monkeypatch: pytest.MonkeyPatch) -> None:
    start_at = datetime(2026, 5, 11, 16, 0, tzinfo=timezone.utc)
    end_at = start_at + timedelta(hours=1)
    matches = [("Deepankar A", "a@example.com"), ("Deepankar B", "b@example.com")]

    monkeypatch.setattr(ce, "_lookup_recipient_matches", lambda user_id, recipient: (matches, []))

    def fail_freebusy(*args: object, **kwargs: object) -> ce.ToolExecution:
        raise AssertionError("freebusy should wait until the user chooses a specific attendee")

    monkeypatch.setattr(ce, "_calendar_freebusy_query", fail_freebusy)

    preparation = ce._prepare_calendar_invite_confirmation(
        user_id="user-1",
        recipient="deepankar",
        start_at=start_at,
        end_at=end_at,
    )

    assert preparation.confirmation is not None
    assert preparation.confirmation["argv"] == []
    assert len(preparation.confirmation["preview"]["recipient_options"]) == 2


def test_calendar_invite_approval_rechecks_manually_entered_email(monkeypatch: pytest.MonkeyPatch) -> None:
    start_at = datetime(2026, 5, 11, 16, 0, tzinfo=timezone.utc)
    end_at = start_at + timedelta(hours=1)
    email = "manual@example.com"
    preview = ce._calendar_invite_preview(
        recipient_hint="manual",
        to=[email],
        subject="Meeting",
        summary="Review this Calendar invite.",
        start=ce._rfc3339(start_at),
        end=ce._rfc3339(end_at),
        when_label=ce._format_calendar_event_window(ce._rfc3339(start_at), ce._rfc3339(end_at), False),
        grounded=[email],  # a manually entered/edited recipient is user_supplied provenance
    )

    monkeypatch.setattr(
        ce,
        "_calendar_freebusy_query",
        lambda user_id, *, calendar_ids, start_at, end_at, time_zone=None: _tool(
            {
                "calendars": {
                    email: {
                        "busy": [
                            {
                                "start": ce._rfc3339(start_at),
                                "end": ce._rfc3339(end_at),
                            }
                        ]
                    }
                }
            }
        ),
    )

    with pytest.raises(ValueError, match="did not send"):
        ce.build_confirmation_argv(preview, user_id="user-1")


def test_parse_explicit_date_day_first() -> None:
    reference = datetime(2026, 5, 12, tzinfo=ZoneInfo("Asia/Kolkata"))
    result = ce._parse_explicit_date("on 14th May 8 pm to 9 pm", now=reference)
    assert result is not None
    parsed, _span = result
    assert parsed.year == 2026
    assert parsed.month == 5
    assert parsed.day == 14


def test_parse_explicit_date_rolls_forward_when_in_past() -> None:
    reference = datetime(2026, 5, 12, tzinfo=ZoneInfo("Asia/Kolkata"))
    result = ce._parse_explicit_date("schedule it on May 4", now=reference)
    assert result is not None
    parsed, _ = result
    assert parsed.year == 2027
    assert parsed.month == 5
    assert parsed.day == 4


def test_parse_explicit_date_iso_form() -> None:
    reference = datetime(2026, 5, 12, tzinfo=ZoneInfo("Asia/Kolkata"))
    result = ce._parse_explicit_date("plan for 2026-12-31 evening", now=reference)
    assert result is not None
    parsed, _ = result
    assert (parsed.year, parsed.month, parsed.day) == (2026, 12, 31)


def test_strip_date_and_subject_phrases_extracts_subject() -> None:
    cleaned, parsed_date, subject = ce._strip_date_and_subject_phrases(
        "send meeting invite to vaibhav tripathi for mutton party on 14th May 8 pm to 9 pm",
        now=datetime(2026, 5, 12, tzinfo=ZoneInfo("Asia/Kolkata")),
    )
    assert subject == "mutton party"
    assert parsed_date is not None
    assert (parsed_date.month, parsed_date.day) == (5, 14)
    assert "14th May" not in cleaned
    assert "mutton party" not in cleaned
    assert "vaibhav tripathi" in cleaned


def test_meeting_invite_intent_extracts_explicit_date_and_subject() -> None:
    intent = ce._meeting_invite_intent(
        "send meeting invite to vaibhav tripathi for mutton party on 14th May 8 pm to 9 pm",
        conversation_history=[],
    )
    assert intent is not None
    assert "vaibhav tripathi" in intent.recipient.lower()
    assert intent.subject == "Mutton Party"
    assert intent.start_at.month == 5
    assert intent.start_at.day == 14
    assert intent.start_at.hour == 20
    assert intent.end_at.hour == 21


def test_calendar_invite_preview_exposes_body_and_editable_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    start_at = datetime(2026, 5, 14, 20, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    end_at = start_at + timedelta(hours=1)
    email = "vaibhav@example.com"

    monkeypatch.setattr(ce, "_lookup_recipient_matches", lambda user_id, recipient: ([("Vaibhav", email)], []))
    monkeypatch.setattr(
        ce,
        "_calendar_freebusy_query",
        lambda user_id, *, calendar_ids, start_at, end_at, time_zone=None: _tool({"calendars": {email: {"busy": []}}}),
    )

    preparation = ce._prepare_calendar_invite_confirmation(
        user_id="user-1",
        recipient="vaibhav",
        start_at=start_at,
        end_at=end_at,
        subject="Mutton Party",
        description="Bring the Marlboros.",
    )

    assert preparation.confirmation is not None
    preview = preparation.confirmation["preview"]
    assert preview["subject"] == "Mutton Party"
    assert preview["body"] == "Bring the Marlboros."
    assert preview["body_preview"] == "Bring the Marlboros."
    assert preview["editable_fields"] == ["to", "subject", "body"]

    argv = preparation.confirmation["argv"]
    event_body = json.loads(argv[argv.index("--json") + 1])
    assert event_body["summary"] == "Mutton Party"
    assert event_body["description"] == "Bring the Marlboros."


def test_llm_intent_fallback_handles_freeform_invite(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeProvider:
        def generate_content(self, *, contents, system_instruction, function_declarations, sampling=None):  # type: ignore[no-untyped-def]
            payload = {
                "kind": "calendar.invite",
                "attendees": ["vaibhav"],
                "subject": "mutton party",
                "description": "Bring the Marlboros.",
                "start_iso": "2026-05-14T20:00:00+05:30",
                "end_iso": "2026-05-14T21:00:00+05:30",
                "needs_clarification": [],
            }
            return ce.LLMResponse(text=json.dumps(payload))

    monkeypatch.setattr(ce, "get_llm_provider", lambda: FakeProvider())

    intent = ce._extract_calendar_invite_intent_llm(
        "lemme know when next month works to meet vaibhav for a mutton party",
        conversation_history=[],
    )

    assert intent is not None
    assert intent.recipient == "vaibhav"
    assert intent.subject == "mutton party"
    assert intent.description == "Bring the Marlboros."
    assert intent.start_at.month == 5
    assert intent.start_at.day == 14
    assert intent.start_at.hour == 20


class _ScriptedProvider:
    """LLM stub that emits a pre-scripted list of function-call rounds, then a final text turn.

    Each entry of `script` is either:
      - a list of (name, args) tuples → emitted as function_calls in that round
      - a string → emitted as a plain-text final response
    """

    def __init__(self, script: list[object]) -> None:
        self._script = list(script)

    def generate_content(self, *, contents, system_instruction, function_declarations, sampling=None):  # type: ignore[no-untyped-def]
        if not self._script:
            return ce.LLMResponse(text="done")
        head = self._script.pop(0)
        if isinstance(head, str):
            return ce.LLMResponse(text=head)
        calls = [
            ce.LLMFunctionCallRequest(id=f"call-{i}", name=name, args=args)
            for i, (name, args) in enumerate(head, start=1)
        ]
        return ce.LLMResponse(text="", function_calls=calls)


def test_calendar_agent_resolves_and_proposes_event(monkeypatch: pytest.MonkeyPatch) -> None:
    email = "vaibhav25006@iiitd.ac.in"
    monkeypatch.setattr(ce, "_lookup_recipient_matches", lambda user_id, query: ([("Vaibhav Tripathi", email)], []))
    monkeypatch.setattr(ce, "_grounded_recipient_matches", lambda user_id, query: ([("Vaibhav Tripathi", email)], []))
    monkeypatch.setattr(
        ce,
        "_calendar_freebusy_query",
        lambda user_id, *, calendar_ids, start_at, end_at, time_zone=None: _tool({"calendars": {email: {"busy": []}}}),
    )

    provider = _ScriptedProvider([
        [("resolve_attendee", {"query": "vaibhav tripathi"})],
        [(
            "propose_event",
            {
                "title": "Mutton Party",
                "attendee_emails": [email],
                "start_iso": "2026-05-14T20:00:00+05:30",
                "end_iso": "2026-05-14T21:00:00+05:30",
                "description": "Bring the Marlboros.",
            },
        )],
    ])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: provider)

    result = ce.handle_calendar_agent_turn(
        user_id="user-1",
        user_email="me@example.com",
        granted_scopes=["calendar"],
        user_message="send meeting invite to vaibhav tripathi for mutton party on 14th May 8 pm to 9 pm",
        conversation_history=[
            {"role": "user", "content": "send meeting invite to vaibhav tripathi for mutton party on 14th May 8 pm to 9 pm", "view_context_json": None},
        ],
    )

    assert result is not None
    assert result.pending_confirmation is not None
    preview = result.pending_confirmation["preview"]
    assert preview["kind"] == "calendar.event_invite"
    assert preview["to"] == [email]
    assert preview["subject"] == "Mutton Party"
    assert preview["body"] == "Bring the Marlboros."
    assert preview["availability_checked"] is True
    tool_names = [tc.tool for tc in result.tool_calls]
    assert tool_names == ["resolve_attendee", "propose_event"]


def test_calendar_agent_cancels_existing_event(monkeypatch: pytest.MonkeyPatch) -> None:
    event = {
        "id": "evt-1",
        "summary": "Mutton Party",
        "start": {"dateTime": "2026-05-14T20:00:00+05:30"},
        "end": {"dateTime": "2026-05-14T21:00:00+05:30"},
    }
    monkeypatch.setattr(
        ce,
        "_calendar_events_list",
        lambda user_id, *, start, end, calendar_id="primary", max_results=12: _tool({"items": [event]}),
    )
    monkeypatch.setattr(ce, "_calendar_event_get", lambda user_id, *, event_id, calendar_id="primary": event)

    provider = _ScriptedProvider([
        [("find_event", {"query": "mutton party"})],
        [("propose_event_cancel", {"event_id": "evt-1"})],
    ])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: provider)

    result = ce.handle_calendar_agent_turn(
        user_id="user-1",
        user_email="me@example.com",
        granted_scopes=["calendar"],
        user_message="delete the mutton party meeting",
        conversation_history=[
            {"role": "user", "content": "delete the mutton party meeting", "view_context_json": None},
        ],
    )

    assert result is not None
    assert result.pending_confirmation is not None
    assert result.pending_confirmation["preview"]["kind"] == "calendar.event_cancel"
    assert result.pending_confirmation["preview"]["event_id"] == "evt-1"
    assert result.pending_confirmation["risk_class"] == "destructive"
    assert "events" in result.pending_confirmation["argv"]
    assert "delete" in result.pending_confirmation["argv"]


def test_calendar_agent_adds_attendee_to_event(monkeypatch: pytest.MonkeyPatch) -> None:
    event = {
        "id": "evt-1",
        "summary": "Standup",
        "start": {"dateTime": "2026-05-13T10:00:00+05:30"},
        "end": {"dateTime": "2026-05-13T10:30:00+05:30"},
        "attendees": [{"email": "old@example.com"}],
    }
    monkeypatch.setattr(
        ce,
        "_calendar_events_list",
        lambda user_id, *, start, end, calendar_id="primary", max_results=12: _tool({"items": [event]}),
    )
    monkeypatch.setattr(ce, "_calendar_event_get", lambda user_id, *, event_id, calendar_id="primary": event)
    monkeypatch.setattr(
        ce,
        "_lookup_recipient_matches",
        lambda user_id, query: ([("Priya", "priya@example.com")], []),
    )
    monkeypatch.setattr(
        ce,
        "_grounded_recipient_matches",
        lambda user_id, query: ([("Priya", "priya@example.com")], []),
    )

    provider = _ScriptedProvider([
        [("find_event", {"query": "standup"})],
        [("resolve_attendee", {"query": "priya"})],
        [(
            "propose_event_update",
            {"event_id": "evt-1", "add_attendee_emails": ["priya@example.com"]},
        )],
    ])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: provider)

    result = ce.handle_calendar_agent_turn(
        user_id="user-1",
        user_email="me@example.com",
        granted_scopes=["calendar"],
        user_message="add priya to the standup meeting",
        conversation_history=[
            {"role": "user", "content": "add priya to the standup meeting", "view_context_json": None},
        ],
    )

    assert result is not None
    assert result.pending_confirmation is not None
    preview = result.pending_confirmation["preview"]
    assert preview["kind"] == "calendar.event_update"
    patch_data = preview["patch"]
    assert {"email": "priya@example.com"} in patch_data["attendees"]
    assert {"email": "old@example.com"} in patch_data["attendees"]


def test_calendar_agent_attaches_attendee_chips_on_multi_match(monkeypatch: pytest.MonkeyPatch) -> None:
    candidates = [
        ("Vaibhav Kumar", "vaibhav23572@iiitd.ac.in"),
        ("Vaibhav Sorot", "vaibhav23573@iiitd.ac.in"),
        ("Vaibhav Tripathi", "vaibhav25006@iiitd.ac.in"),
    ]
    monkeypatch.setattr(ce, "_lookup_recipient_matches", lambda user_id, query: (candidates, []))
    monkeypatch.setattr(ce, "_grounded_recipient_matches", lambda user_id, query: (candidates, []))

    provider = _ScriptedProvider([
        [("resolve_attendee", {"query": "vaibhav"})],
        "I found 3 contacts for Vaibhav. Please pick one.",
    ])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: provider)

    result = ce.handle_calendar_agent_turn(
        user_id="user-1",
        user_email="me@example.com",
        granted_scopes=["calendar"],
        user_message="check vaibhav's calendar today",
        conversation_history=[
            {"role": "user", "content": "check vaibhav's calendar today", "view_context_json": None},
        ],
    )

    assert result is not None
    assert result.metadata is not None
    options = result.metadata["prompt_options"]
    assert options["kind"] == "attendee_selection"
    assert {opt["value"] for opt in options["options"]} == {email for _name, email in candidates}
    assert options["options"][0]["label"].startswith("Vaibhav Kumar")


def test_calendar_agent_does_not_attach_chips_for_single_match(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ce,
        "_lookup_recipient_matches",
        lambda user_id, query: ([("Vaibhav Tripathi", "vaibhav25006@iiitd.ac.in")], []),
    )

    provider = _ScriptedProvider([
        [("resolve_attendee", {"query": "vaibhav tripathi"})],
        "Vaibhav Tripathi looks free this afternoon.",
    ])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: provider)

    result = ce.handle_calendar_agent_turn(
        user_id="user-1",
        user_email="me@example.com",
        granted_scopes=["calendar"],
        user_message="check vaibhav tripathi's calendar",
        conversation_history=[
            {"role": "user", "content": "check vaibhav tripathi's calendar", "view_context_json": None},
        ],
    )

    assert result is not None
    assert result.metadata is None


def test_calendar_agent_skips_non_workspace_messages() -> None:
    result = ce.handle_calendar_agent_turn(
        user_id="user-1",
        user_email="me@example.com",
        granted_scopes=["gmail"],
        user_message="what is the weather today",
        conversation_history=[],
    )
    assert result is None


def test_calendar_agent_routes_mail_intent_to_propose_send_email(monkeypatch: pytest.MonkeyPatch) -> None:
    email = "vaibhav25006@iiitd.ac.in"
    monkeypatch.setattr(ce, "_lookup_recipient_matches", lambda user_id, query: ([("Vaibhav Tripathi", email)], []))
    monkeypatch.setattr(ce, "_grounded_recipient_matches", lambda user_id, query: ([("Vaibhav Tripathi", email)], []))
    monkeypatch.setattr(
        ce,
        "_gmail_send_as_for_user",
        lambda user_id: {
            "signature_html": "",
            "signature_text": "",
            "send_as_email": "me@example.com",
            "display_name": "Me",
        },
    )

    provider = _ScriptedProvider([
        [("resolve_attendee", {"query": "vaibhav tripathi"})],
        [(
            "propose_send_email",
            {
                "to": [email],
                "subject": "Fish party",
                "body": "Hey Vaibhav,\n\nWhen are you free this week for a fish party? Let me know what works.\n\nThanks!",
            },
        )],
    ])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: provider)

    result = ce.handle_calendar_agent_turn(
        user_id="user-1",
        user_email="me@example.com",
        granted_scopes=["gmail", "calendar"],
        user_message="first mail vaibhav tripathi asking when is he free for fish party",
        conversation_history=[
            {
                "role": "user",
                "content": "first mail vaibhav tripathi asking when is he free for fish party",
                "view_context_json": None,
            }
        ],
    )

    assert result is not None
    assert result.pending_confirmation is not None
    preview = result.pending_confirmation["preview"]
    assert preview["kind"] == "gmail.send"
    assert preview["to"] == [email]
    assert preview["subject"] == "Fish party"
    assert "fish party" in preview["body"].lower()
    tool_names = [tc.tool for tc in result.tool_calls]
    assert tool_names == ["resolve_attendee", "propose_send_email"]


def test_agent_search_threads_returns_summaries(monkeypatch: pytest.MonkeyPatch) -> None:
    list_payload = {"threads": [{"id": "thr-1"}, {"id": "thr-2"}]}
    thread_payload = {
        "id": "thr-1",
        "messages": [
            {
                "snippet": "Hi, can we sync?",
                "payload": {
                    "headers": [
                        {"name": "Subject", "value": "Q4 planning"},
                        {"name": "From", "value": "Vaibhav <vaibhav@example.com>"},
                        {"name": "Date", "value": "Mon, 12 May 2026 10:00:00 +0530"},
                    ]
                },
            }
        ],
    }
    monkeypatch.setattr(ce, "_threads_list", lambda user_id, *, query, max_results=5: _tool(list_payload))
    monkeypatch.setattr(ce, "_thread_get", lambda user_id, thread_id: _tool(thread_payload))

    result = ce._agent_tool_search_threads("user-1", query="from:vaibhav", max_results=2)
    assert result["threads"][0]["thread_id"] == "thr-1"
    assert result["threads"][0]["subject"] == "Q4 planning"
    assert result["threads"][0]["from"] == "Vaibhav <vaibhav@example.com>"


def test_agent_propose_reply_builds_threaded_send(monkeypatch: pytest.MonkeyPatch) -> None:
    reply_thread = {
        "id": "thr-1",
        "messages": [
            {
                "payload": {
                    "headers": [
                        {"name": "Subject", "value": "Project Atlas"},
                        {"name": "From", "value": "Priya <priya@example.com>"},
                        {"name": "Message-ID", "value": "<abc@mail.example.com>"},
                        {"name": "References", "value": "<old@mail.example.com>"},
                    ]
                }
            }
        ],
    }
    monkeypatch.setattr(ce, "gws_exec", lambda argv, user_id: _tool(reply_thread))
    monkeypatch.setattr(
        ce,
        "_gmail_send_as_for_user",
        lambda user_id: {
            "signature_html": "",
            "signature_text": "",
            "send_as_email": "me@example.com",
            "display_name": "Me",
        },
    )

    result = ce._agent_tool_propose_reply(
        "user-1",
        thread_id="thr-1",
        body="Sounds good — see you Thursday.",
    )
    assert result["type"] == "confirmation_request"
    preview = result["confirmation"]["preview"]
    assert preview["kind"] == "gmail.send"
    assert preview["to"] == ["priya@example.com"]
    assert preview["subject"] == "Re: Project Atlas"
    assert preview["thread_id"] == "thr-1"
    assert preview["in_reply_to"] == "<abc@mail.example.com>"
    assert preview["references"] == "<old@mail.example.com>"


def test_agent_propose_reply_uses_last_non_self_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    reply_thread = {
        "id": "thr-1",
        "messages": [
            {
                "payload": {
                    "headers": [
                        {"name": "Subject", "value": "Project Atlas"},
                        {"name": "From", "value": "Priya <priya@example.com>"},
                        {"name": "Message-ID", "value": "<priya@mail.example.com>"},
                    ]
                }
            },
            {
                "payload": {
                    "headers": [
                        {"name": "Subject", "value": "Re: Project Atlas"},
                        {"name": "From", "value": "Me <me@example.com>"},
                        {"name": "Message-ID", "value": "<me@mail.example.com>"},
                        {"name": "References", "value": "<priya@mail.example.com>"},
                    ]
                }
            },
        ],
    }
    monkeypatch.setattr(ce, "gws_exec", lambda argv, user_id: _tool(reply_thread))
    monkeypatch.setattr(
        ce,
        "_gmail_send_as_for_user",
        lambda user_id: {
            "signature_html": "",
            "signature_text": "",
            "send_as_email": "me@example.com",
            "send_as_emails": ["me@example.com", "alias@example.com"],
            "display_name": "Me",
        },
    )

    result = ce._agent_tool_propose_reply("user-1", thread_id="thr-1", body="Thanks.")

    preview = result["confirmation"]["preview"]
    assert preview["to"] == ["priya@example.com"]
    assert preview["in_reply_to"] == "<me@mail.example.com>"
    assert preview["references"] == "<priya@mail.example.com>"


def test_prepare_reply_uses_last_non_self_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    thread = {
        "id": "thr-2",
        "messages": [
            {
                "payload": {
                    "headers": [
                        {"name": "Subject", "value": "Project Atlas"},
                        {"name": "From", "value": "Priya <priya@example.com>"},
                        {"name": "Message-ID", "value": "<priya@mail.example.com>"},
                    ]
                }
            },
            {
                "payload": {
                    "headers": [
                        {"name": "Subject", "value": "Re: Project Atlas"},
                        {"name": "From", "value": "Alias <alias@example.com>"},
                        {"name": "Message-ID", "value": "<alias@mail.example.com>"},
                        {"name": "References", "value": "<priya@mail.example.com>"},
                    ]
                }
            },
        ],
    }
    monkeypatch.setattr(ce, "_locate_thread_by_topic", lambda user_id, target: (thread, []))
    monkeypatch.setattr(
        ce,
        "_gmail_send_as_for_user",
        lambda user_id: {
            "signature_html": "",
            "signature_text": "",
            "send_as_email": "me@example.com",
            "send_as_emails": ["me@example.com", "alias@example.com"],
            "display_name": "Me",
        },
    )

    confirmation, _tool_calls = ce._prepare_reply_confirmation(
        user_id="user-1",
        target="atlas",
        body="Thanks.",
    )

    preview = confirmation["preview"]
    assert preview["kind"] == "gmail.draft"
    assert preview["to"] == ["priya@example.com"]
    assert preview["in_reply_to"] == "<alias@mail.example.com>"
    assert preview["references"] == "<priya@mail.example.com>"


def test_agent_propose_thread_archive_produces_modify_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ce,
        "_thread_get",
        lambda user_id, thread_id: _tool({
            "messages": [
                {"payload": {"headers": [{"name": "Subject", "value": "Old promo"}]}}
            ]
        }),
    )

    result = ce._agent_tool_propose_thread_archive("user-1", thread_id="thr-9")
    confirmation = result["confirmation"]
    assert confirmation["preview"]["kind"] == "gmail.thread_archive"
    assert confirmation["preview"]["subject"] == "Old promo"
    assert "INBOX" in confirmation["argv"][-1]
    assert "modify" in confirmation["argv"]


def test_calendar_agent_dispatches_reply_via_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    search_payload = {
        "threads": [
            {
                "thread_id": "thr-7",
                "subject": "Lunch tomorrow",
                "from": "Vaibhav <vaibhav@example.com>",
                "date": "Mon, 12 May 2026",
                "snippet": "Are you in?",
                "message_count": 1,
            }
        ]
    }

    def fake_search(user_id, *, query, max_results=5):
        return {"query": query, "threads": search_payload["threads"]}

    def fake_reply(user_id, *, thread_id, body):
        return {
            "type": "confirmation_request",
            "confirmation": {
                "argv": ["gmail", "users", "messages", "send"],
                "preview": {"kind": "gmail.send", "to": ["vaibhav@example.com"], "subject": "Re: Lunch tomorrow", "body": body, "thread_id": thread_id},
                "risk_class": "mutation",
            },
        }

    monkeypatch.setattr(ce, "_agent_tool_search_threads", fake_search)
    monkeypatch.setattr(ce, "_agent_tool_propose_reply", fake_reply)

    provider = _ScriptedProvider([
        [("search_threads", {"query": "from:vaibhav lunch"})],
        [("propose_reply", {"thread_id": "thr-7", "body": "Yes! See you at 1pm."})],
    ])
    monkeypatch.setattr(ce, "get_llm_provider", lambda: provider)

    result = ce.handle_calendar_agent_turn(
        user_id="user-1",
        user_email="me@example.com",
        granted_scopes=["gmail"],
        user_message="reply to vaibhav's lunch email saying yes",
        conversation_history=[
            {"role": "user", "content": "reply to vaibhav's lunch email saying yes", "view_context_json": None}
        ],
    )

    assert result is not None
    assert result.pending_confirmation is not None
    assert result.pending_confirmation["preview"]["thread_id"] == "thr-7"
    assert [tc.tool for tc in result.tool_calls] == ["search_threads", "propose_reply"]


def test_looks_like_email_action_recognises_mail_phrasings() -> None:
    positive = [
        "mail him asking for the report",
        "email vaibhav tripathi about Friday",
        "send him a message saying thanks",
        "draft a reply to priya",
        "compose a note to the team",
    ]
    for message in positive:
        assert ce._looks_like_email_action(message), message

    negative = [
        "what is the weather today",
        "schedule a meeting with vaibhav",
    ]
    for message in negative:
        assert not ce._looks_like_email_action(message), message


def test_handle_mutation_turn_falls_back_to_llm_when_regex_misses(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_intent = ce.MeetingInviteIntent(
        recipient="vaibhav",
        start_at=datetime(2026, 5, 14, 20, 0, tzinfo=ZoneInfo("Asia/Kolkata")),
        end_at=datetime(2026, 5, 14, 21, 0, tzinfo=ZoneInfo("Asia/Kolkata")),
        subject="mutton party",
        description=None,
    )
    monkeypatch.setattr(ce, "_meeting_invite_intent", lambda message, *, conversation_history: None)
    monkeypatch.setattr(
        ce,
        "_extract_calendar_invite_intent_llm",
        lambda message, *, conversation_history, now=None: fake_intent,
    )
    monkeypatch.setattr(
        ce,
        "_prepare_calendar_invite_confirmation",
        lambda **kwargs: ce.CalendarInvitePreparation(
            confirmation={"argv": ["calendar", "events", "insert"], "preview": {"kind": "calendar.event_invite"}, "risk_class": "mutation"},
            tool_calls=[],
            assistant_content="prepared",
        ),
    )

    result = ce._handle_mutation_turn(
        user_id="user-1",
        user_message="block 8 to 9 pm with vaibhav for a meeting on 14th May",
        conversation_history=[],
    )

    assert result is not None
    assert result.pending_confirmation is not None
    assert result.assistant_content == "prepared"
