"""Recipient-fabrication guard tests.

Covers the recipient-provenance mitigation: a Gmail/Calendar recipient may only be
armed if it is user_supplied, grounded (Contacts/Directory), or workspace_derived.
See docs/planning/RECIPIENT_HALLUCINATION_MITIGATION_PLAN.md.
"""

from __future__ import annotations

import base64
import json
import sqlite3
from email.message import EmailMessage

import pytest

import backend.chat_engine as ce
from backend.api.confirmations import _merged_preview
from backend.models.schemas import EditConfirmationRequest


@pytest.fixture(autouse=True)
def _stub_send_as(monkeypatch: pytest.MonkeyPatch) -> None:
    # Avoid a real gws_exec sendAs lookup when building send previews.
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


def _gmail_send_argv(*, to=None, cc=None, bcc=None, subject="Hi", body="Hello") -> list[str]:
    msg = EmailMessage()
    if to:
        msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if bcc:
        msg["Bcc"] = ", ".join(bcc)
    msg["Subject"] = subject
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii").rstrip("=")
    return [
        "gmail", "users", "messages", "send",
        "--params", json.dumps({"userId": "me"}),
        "--json", json.dumps({"raw": raw}),
    ]


def _people_tool(payload: dict) -> ce.ToolExecution:
    return ce.ToolExecution(
        tool="gws_exec",
        argv=[],
        result_json=payload,
        exit_code=0,
        duration_ms=0,
    )


# --- RecipientProvenanceContext --------------------------------------------------

def test_context_seeds_user_typed_emails() -> None:
    ctx = ce.RecipientProvenanceContext.for_turn("please email Foo@Bar.com about the rent")
    assert ctx.allows("foo@bar.com")  # case-insensitive
    assert not ctx.allows("someone@else.com")


def test_context_partition() -> None:
    ctx = ce.RecipientProvenanceContext(allowed={"a@x.com"})
    allowed, rejected = ctx.partition(["a@x.com", "b@y.com"])
    assert allowed == ["a@x.com"]
    assert rejected == ["b@y.com"]


# --- build_confirmation_argv fail-closed guard (F9 / R-A) ------------------------

def test_build_confirmation_argv_fails_closed_without_grounded() -> None:
    preview = ce._gmail_send_preview(mode="new", to=["x@y.com"], subject="s", body="b", summary="")
    assert preview["grounded_recipients"] is None
    with pytest.raises(ValueError):
        ce.build_confirmation_argv(preview, user_id=None)


def test_build_confirmation_argv_blocks_recipient_outside_grounded_set() -> None:
    preview = ce._gmail_send_preview(
        mode="new", to=["x@y.com"], subject="s", body="b", summary="", grounded=["other@y.com"]
    )
    with pytest.raises(ValueError):
        ce.build_confirmation_argv(preview, user_id=None)


def test_build_confirmation_argv_rejects_invalid_recipient_syntax() -> None:
    preview = ce._gmail_send_preview(
        mode="new", to=["not-an-email"], subject="s", body="b", summary="", grounded=["not-an-email"]
    )
    with pytest.raises(ValueError, match="valid email"):
        ce.build_confirmation_argv(preview, user_id=None)


def test_build_confirmation_argv_allows_grounded_recipient() -> None:
    preview = ce._gmail_send_preview(
        mode="new", to=["x@y.com"], subject="s", body="b", summary="", grounded=["x@y.com"]
    )
    argv = ce.build_confirmation_argv(preview, user_id=None)
    assert argv[:4] == ["gmail", "users", "messages", "send"]


def test_external_grounded_recipient_not_over_blocked() -> None:
    # A reply recipient (workspace_derived from a thread) need not be in Contacts.
    preview = ce._gmail_send_preview(
        mode="reply", to=["stranger@external.com"], subject="Re: x", body="b", summary="",
        grounded=["stranger@external.com"],
    )
    argv = ce.build_confirmation_argv(preview, user_id=None)
    assert argv[:4] == ["gmail", "users", "messages", "send"]


# --- propose_send_email (agent path) --------------------------------------------

def test_propose_send_email_rejects_fabricated_recipient() -> None:
    """The reported incident: 'email anjali ...' must not arm a guessed address."""
    ctx = ce.RecipientProvenanceContext()  # nothing grounded; user never typed an address
    result = ce._agent_tool_propose_send_email(
        user_id="u",
        to=["anjali@iiitd.ac.in"],
        subject="EMI",
        body="There will be a delay this month.",
        context=ctx,
    )
    conf = result["confirmation"]
    assert conf["argv"] == []                      # nothing armed
    assert conf["preview"]["to"] == []             # fabricated address not placed in To
    assert conf["preview"]["grounded_recipients"] == []
    assert "verify" in conf["preview"]["summary"].lower()


def test_propose_send_email_allows_user_typed_recipient() -> None:
    ctx = ce.RecipientProvenanceContext.for_turn("email foo@bar.com about rent")
    result = ce._agent_tool_propose_send_email(
        user_id="u", to=["foo@bar.com"], subject="Rent", body="Hi", context=ctx
    )
    conf = result["confirmation"]
    assert conf["preview"]["to"] == ["foo@bar.com"]
    assert conf["argv"], "a user-typed recipient should be armed"


def test_resolve_attendee_grounds_then_send_is_armed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ce, "_grounded_recipient_matches",
        lambda user_id, query: ([("Anjali Rao", "anjali.rao@example.com")], []),
    )
    ctx = ce.RecipientProvenanceContext()
    out = ce._agent_tool_resolve_attendee("u", query="anjali", context=ctx)
    assert out["match_count"] == 1
    assert ctx.allows("anjali.rao@example.com")
    armed = ce._agent_tool_propose_send_email(
        user_id="u", to=["anjali.rao@example.com"], subject="x", body="hi", context=ctx
    )
    assert armed["confirmation"]["argv"]


def test_resolve_attendee_multiple_matches_do_not_arm_send(monkeypatch: pytest.MonkeyPatch) -> None:
    """M2: ambiguous candidates require a user choice before any one candidate is armed."""
    monkeypatch.setattr(
        ce,
        "_grounded_recipient_matches",
        lambda user_id, query: (
            [("Anjali Rao", "anjali.rao@example.com"), ("Anjali Mehta", "anjali.mehta@example.com")],
            [],
        ),
    )
    ctx = ce.RecipientProvenanceContext()
    out = ce._agent_tool_resolve_attendee("u", query="anjali", context=ctx)
    assert out["match_count"] == 2
    assert not ctx.allows("anjali.rao@example.com")

    proposed = ce._agent_tool_propose_send_email(
        user_id="u", to=["anjali.rao@example.com"], subject="x", body="hi", context=ctx
    )
    assert proposed["confirmation"]["argv"] == []
    assert proposed["confirmation"]["preview"]["to"] == []


def test_resolve_attendee_selected_candidate_can_be_re_resolved_and_armed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Continuation flow: after ambiguity, re-resolving the chosen candidate refreshes provenance."""
    responses = [
        (
            [("Anjali Rao", "anjali.rao@example.com"), ("Anjali Mehta", "anjali.mehta@example.com")],
            [],
        ),
        ([("Anjali Mehta", "anjali.mehta@example.com")], []),
    ]

    def fake_grounded_matches(user_id: str, query: str):
        return responses.pop(0)

    monkeypatch.setattr(ce, "_grounded_recipient_matches", fake_grounded_matches)
    ctx = ce.RecipientProvenanceContext()

    first = ce._agent_tool_resolve_attendee("u", query="anjali", context=ctx)
    assert first["match_count"] == 2
    assert not ctx.allows("anjali.mehta@example.com")

    selected = ce._agent_tool_resolve_attendee("u", query="Anjali Mehta", context=ctx)
    assert selected["match_count"] == 1
    assert ctx.allows("anjali.mehta@example.com")

    proposed = ce._agent_tool_propose_send_email(
        user_id="u", to=["anjali.mehta@example.com"], subject="x", body="hi", context=ctx
    )
    assert proposed["confirmation"]["preview"]["to"] == ["anjali.mehta@example.com"]
    assert proposed["confirmation"]["argv"]


def test_resolve_attendee_multiple_matches_do_not_arm_event(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ce,
        "_grounded_recipient_matches",
        lambda user_id, query: (
            [("Anjali Rao", "anjali.rao@example.com"), ("Anjali Mehta", "anjali.mehta@example.com")],
            [],
        ),
    )
    ctx = ce.RecipientProvenanceContext()
    ce._agent_tool_resolve_attendee("u", query="anjali", context=ctx)

    proposed = ce._agent_tool_propose_event(
        user_id="u",
        title="Sync",
        attendee_emails=["anjali.rao@example.com"],
        start_iso="2026-06-01T10:00:00+05:30",
        end_iso="2026-06-01T10:30:00+05:30",
        context=ctx,
    )
    assert proposed["confirmation"]["argv"] == []
    assert proposed["confirmation"]["preview"]["to"] == []


def test_resolve_attendee_does_not_ground_bare_model_email(monkeypatch: pytest.MonkeyPatch) -> None:
    """Codex F4: a raw model-supplied email is not grounded on syntax alone."""
    monkeypatch.setattr(ce, "_grounded_recipient_matches", lambda user_id, query: ([], []))
    ctx = ce.RecipientProvenanceContext()  # the user never typed this address
    out = ce._agent_tool_resolve_attendee("u", query="anjali@iiitd.ac.in", context=ctx)
    assert out["match_count"] == 0
    assert not ctx.allows("anjali@iiitd.ac.in")


def test_grounded_lookup_combines_contacts_and_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    """M4: personal Contacts must not hide org Directory ambiguity."""
    monkeypatch.setattr(
        ce,
        "_search_people_contacts",
        lambda user_id, query: _people_tool({
            "results": [{
                "person": {
                    "names": [{"displayName": "Anjali Contact"}],
                    "emailAddresses": [{"value": "anjali.contact@example.com"}],
                }
            }]
        }),
    )
    monkeypatch.setattr(ce, "_search_other_contacts", lambda user_id, query: _people_tool({"results": []}))
    monkeypatch.setattr(
        ce,
        "_search_directory_people",
        lambda user_id, query: _people_tool({
            "people": [{
                "names": [{"displayName": "Anjali Directory"}],
                "emailAddresses": [{"value": "anjali.directory@example.com"}],
            }]
        }),
    )

    matches, tool_calls = ce._lookup_recipient_matches("u", "anjali")

    assert [email for _, email in matches] == [
        "anjali.contact@example.com",
        "anjali.directory@example.com",
    ]
    assert len(tool_calls) == 3


# --- workspace_derived scoping (Codex C5) ---------------------------------------

def test_harvest_only_grounds_people_results() -> None:
    ctx = ce.RecipientProvenanceContext()
    # A Gmail search hit must NOT authorise a new recipient (no history-trawl).
    ce._harvest_provenance_from_read(
        ctx, ["gmail", "users", "threads", "list", "--params", "{}"],
        {"threads": [{"snippet": "ping random@evil.com"}]},
    )
    assert not ctx.allows("random@evil.com")
    # A People lookup result IS grounded.
    ce._harvest_provenance_from_read(
        ctx, ["people", "people", "searchContacts", "--params", "{}"],
        {"results": [{"person": {"emailAddresses": [{"value": "real@corp.com"}]}}]},
    )
    assert ctx.allows("real@corp.com")


# --- generic gws_exec path (Codex F7 / C6) --------------------------------------

def test_validate_mutation_rejects_cc_and_bcc() -> None:
    ctx = ce.RecipientProvenanceContext(allowed={"to@x.com", "cc@x.com", "bcc@x.com"})
    with pytest.raises(ValueError, match="Cc/Bcc"):
        ce._validate_mutation_argv(_gmail_send_argv(to=["to@x.com"], cc=["cc@x.com"]), ctx)
    with pytest.raises(ValueError, match="Cc/Bcc"):
        ce._validate_mutation_argv(_gmail_send_argv(to=["to@x.com"], bcc=["bcc@x.com"]), ctx)


def test_gws_exec_blocks_ungrounded_raw_send() -> None:
    ctx = ce.RecipientProvenanceContext()  # nothing grounded
    result = ce.gws_exec(_gmail_send_argv(to=["anjali@iiitd.ac.in"]), "u", ctx)
    assert result.exit_code != 0
    assert "verified" in str(result.result_json).lower()


def test_gws_exec_arms_grounded_raw_send_and_stamps_preview() -> None:
    ctx = ce.RecipientProvenanceContext(allowed={"foo@bar.com"})
    result = ce.gws_exec(_gmail_send_argv(to=["foo@bar.com"]), "u", ctx)
    assert result.exit_code == 0
    conf = result.result_json["confirmation"]
    assert conf["preview"]["grounded_recipients"] == ["foo@bar.com"]
    # And the approve-time guard accepts the stamped preview.
    assert ce.build_confirmation_argv(conf["preview"], user_id=None)[:4] == [
        "gmail", "users", "messages", "send",
    ]


# --- manual edit provenance (Codex R-C) -----------------------------------------

def test_edit_stamps_manual_recipient_as_grounded() -> None:
    preview = {"kind": "gmail.send", "to": [], "grounded_recipients": []}
    merged = _merged_preview(preview, EditConfirmationRequest(to=["typed@example.com"]))
    assert merged["to"] == ["typed@example.com"]
    assert "typed@example.com" in merged["grounded_recipients"]
    # The guard then accepts the user-edited recipient.
    merged.update({"subject": "s", "body": "b", "summary": ""})
    assert ce.build_confirmation_argv(merged, user_id=None)[:4] == [
        "gmail", "users", "messages", "send",
    ]


def test_edit_dedupes_manual_recipient_provenance() -> None:
    preview = {
        "kind": "gmail.send",
        "to": ["typed@example.com"],
        "grounded_recipients": ["typed@example.com"],
    }
    merged = _merged_preview(preview, EditConfirmationRequest(to=["typed@example.com", "other@example.com"]))
    assert merged["grounded_recipients"] == ["typed@example.com", "other@example.com"]


def test_edit_rejects_invalid_manual_recipient() -> None:
    preview = {"kind": "gmail.send", "to": [], "grounded_recipients": []}
    with pytest.raises(ValueError, match="valid email"):
        _merged_preview(preview, EditConfirmationRequest(to=["anjali"]))


# --- Review round 1 fixes --------------------------------------------------------

def _calendar_patch_argv(attendees: list[str], *, event_id: str = "e1") -> list[str]:
    return [
        "calendar", "events", "patch",
        "--params", json.dumps({"calendarId": "primary", "eventId": event_id, "sendUpdates": "all"}),
        "--json", json.dumps({"attendees": [{"email": e} for e in attendees]}),
    ]


def _row(role: str, content: str) -> sqlite3.Row:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn.execute("select ? as role, ? as content", (role, content)).fetchone()


def test_provenance_seed_is_row_safe() -> None:
    """F4: conversation_history items are sqlite3.Row (not Mapping)."""
    history = [_row("user", "email alice@example.com about rent"), _row("assistant", "ok")]
    ctx = ce._provenance_context_from_history(history)
    assert ctx.allows("alice@example.com")


def test_provenance_seed_ignores_unrelated_prior_user_addresses() -> None:
    """User-supplied provenance is latest-turn only, not a history trawl."""
    history = [
        _row("user", "look up old@example.com in my mail"),
        _row("assistant", "I found a thread."),
        _row("user", "email anjali saying hello"),
    ]
    ctx = ce._provenance_context_from_history(history)
    assert not ctx.allows("old@example.com")


def test_propose_event_update_rejects_fabricated_attendee(monkeypatch: pytest.MonkeyPatch) -> None:
    """F1: a model-invented attendee must not be added to an existing event."""
    monkeypatch.setattr(
        ce, "_calendar_event_get",
        lambda user_id, *, event_id, calendar_id="primary": {
            "summary": "Standup", "attendees": [{"email": "existing@corp.com"}]
        },
    )
    ctx = ce.RecipientProvenanceContext()  # nothing grounded
    out = ce._agent_tool_propose_event_update(
        user_id="u", event_id="e1", add_attendee_emails=["anjali@iiitd.ac.in"], context=ctx
    )
    assert "error" in out and "anjali@iiitd.ac.in" in out["error"]
    assert out.get("type") != "confirmation_request"


def test_propose_event_update_allows_grounded_attendee(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ce, "_calendar_event_get",
        lambda user_id, *, event_id, calendar_id="primary": {
            "summary": "Standup", "attendees": [{"email": "existing@corp.com"}]
        },
    )
    ctx = ce.RecipientProvenanceContext(allowed={"anjali.rao@example.com"})
    out = ce._agent_tool_propose_event_update(
        user_id="u", event_id="e1", add_attendee_emails=["anjali.rao@example.com"], context=ctx
    )
    assert out.get("type") == "confirmation_request"
    emails = {a["email"] for a in out["confirmation"]["preview"]["patch"]["attendees"]}
    assert "anjali.rao@example.com" in emails and "existing@corp.com" in emails


def test_validate_rejects_ungrounded_calendar_patch_attendee() -> None:
    """F2: generic gws_exec calendar patch/update must provenance-check attendees."""
    ctx = ce.RecipientProvenanceContext()
    with pytest.raises(ValueError, match="verified"):
        ce._validate_mutation_argv(_calendar_patch_argv(["anjali@iiitd.ac.in"]), ctx)


def test_validate_allows_grounded_calendar_patch_attendee() -> None:
    ctx = ce.RecipientProvenanceContext(allowed={"a@corp.com"})
    ce._validate_mutation_argv(_calendar_patch_argv(["a@corp.com"]), ctx)  # must not raise


def _raw(to: str) -> str:
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = "x"
    msg.set_content("hi")
    return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii").rstrip("=")


def test_validate_blocks_ungrounded_drafts_update() -> None:
    """R2-1: a sibling mutation verb (drafts.update) must not smuggle a fabricated recipient."""
    ctx = ce.RecipientProvenanceContext()
    argv = [
        "gmail", "users", "drafts", "update",
        "--params", json.dumps({"userId": "me", "id": "d1"}),
        "--json", json.dumps({"message": {"raw": _raw("anjali@iiitd.ac.in")}}),
    ]
    with pytest.raises(ValueError, match="verified"):
        ce._validate_mutation_argv(argv, ctx)


def test_generic_confirmation_approval_revalidates_recipients() -> None:
    """Approve-time guard rejects stale generic confirmations with no persisted provenance."""
    argv = [
        "gmail", "users", "drafts", "update",
        "--params", json.dumps({"userId": "me", "id": "d1"}),
        "--json", json.dumps({"message": {"raw": _raw("anjali@iiitd.ac.in")}}),
    ]
    preview = {"kind": "generic.command", "summary": "Review this command.", "argv": argv}

    with pytest.raises(ValueError, match="verified"):
        ce.validate_confirmation_argv_recipients(argv, preview)


def test_generic_confirmation_persists_grounded_recipients_for_approval() -> None:
    argv = [
        "gmail", "users", "drafts", "update",
        "--params", json.dumps({"userId": "me", "id": "d1"}),
        "--json", json.dumps({"message": {"raw": _raw("grounded@example.com")}}),
    ]
    ctx = ce.RecipientProvenanceContext(allowed={"grounded@example.com"})
    result = ce.gws_exec(argv, "u", ctx)

    conf = result.result_json["confirmation"]
    assert conf["preview"]["kind"] == "generic.command"
    assert conf["preview"]["grounded_recipients"] == ["grounded@example.com"]
    ce.validate_confirmation_argv_recipients(argv, conf["preview"])


def test_validate_rejects_drafts_send_by_id() -> None:
    """Existing draft recipients are hidden from the generic validator."""
    argv = [
        "gmail", "users", "drafts", "send",
        "--params", json.dumps({"userId": "me"}),
        "--json", json.dumps({"id": "draft-1"}),
    ]
    with pytest.raises(ValueError, match="hidden"):
        ce._validate_mutation_argv(argv, ce.RecipientProvenanceContext())


def test_validate_blocks_to_param_send_without_raw() -> None:
    """R2-1: the executor accepts a {to: ...} param without a raw payload; still guard it."""
    ctx = ce.RecipientProvenanceContext()
    argv = [
        "gmail", "users", "messages", "send",
        "--params", json.dumps({"userId": "me"}),
        "--json", json.dumps({"to": "anjali@iiitd.ac.in", "subject": "x", "body": "hi"}),
    ]
    with pytest.raises(ValueError, match="verified"):
        ce._validate_mutation_argv(argv, ctx)


def test_validate_rejects_duplicate_json_body() -> None:
    """R2-2: a second --json overrides the first in the executor; reject duplicates."""
    ctx = ce.RecipientProvenanceContext(allowed={"ok@corp.com"})
    argv = [
        "gmail", "users", "messages", "send",
        "--json", json.dumps({"raw": _raw("ok@corp.com")}),
        "--json", json.dumps({"raw": _raw("evil@attacker.com")}),
    ]
    with pytest.raises(ValueError, match="repeated"):
        ce._validate_mutation_argv(argv, ctx)


def test_validate_blocks_ungrounded_calendar_update_attendee() -> None:
    ctx = ce.RecipientProvenanceContext()
    argv = [
        "calendar", "events", "update",
        "--params", json.dumps({"calendarId": "primary", "eventId": "e1"}),
        "--json", json.dumps({"attendees": [{"email": "anjali@iiitd.ac.in"}]}),
    ]
    with pytest.raises(ValueError, match="verified"):
        ce._validate_mutation_argv(argv, ctx)


def test_validate_rejects_calendar_quickadd() -> None:
    argv = [
        "calendar", "events", "quickAdd",
        "--params", json.dumps({"calendarId": "primary", "sendUpdates": "all"}),
        "--json", json.dumps({"text": "meet anjali@iiitd.ac.in tomorrow at 10"}),
    ]
    with pytest.raises(ValueError, match="quickAdd"):
        ce._validate_mutation_argv(argv, ce.RecipientProvenanceContext())


def test_validate_rejects_opaque_calendar_notification_update() -> None:
    argv = [
        "calendar", "events", "patch",
        "--params", json.dumps({"calendarId": "primary", "eventId": "e1", "sendUpdates": "all"}),
        "--json", json.dumps({"summary": "New title"}),
    ]
    with pytest.raises(ValueError, match="hidden attendees"):
        ce._validate_mutation_argv(argv, ce.RecipientProvenanceContext())


def test_validate_rejects_legacy_opaque_calendar_notification_update() -> None:
    argv = [
        "calendar", "events", "patch",
        "--params", json.dumps({"calendarId": "primary", "eventId": "e1", "sendNotifications": True}),
        "--json", json.dumps({"summary": "New title"}),
    ]
    with pytest.raises(ValueError, match="hidden attendees"):
        ce._validate_mutation_argv(argv, ce.RecipientProvenanceContext())


def test_validate_rejects_stale_opaque_calendar_notification_confirmation() -> None:
    argv = [
        "calendar", "events", "patch",
        "--params", json.dumps({"calendarId": "primary", "eventId": "other-event", "sendUpdates": "all"}),
        "--json", json.dumps({"summary": "New title"}),
    ]
    preview = {"kind": "calendar.event_update", "event_id": "selected-event", "calendar_id": "primary"}
    with pytest.raises(ValueError, match="hidden attendees"):
        ce.validate_confirmation_argv_recipients(argv, preview)


def test_structured_calendar_update_authorizes_object_bound_notifications() -> None:
    argv = [
        "calendar", "events", "patch",
        "--params", json.dumps({"calendarId": "primary", "eventId": "selected-event", "sendUpdates": "all"}),
        "--json", json.dumps({"summary": "New title"}),
    ]
    preview = {"kind": "calendar.event_update", "event_id": "selected-event", "calendar_id": "primary"}
    ce.validate_confirmation_argv_recipients(argv, preview)


def test_structured_event_update_persists_attendee_provenance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ce, "_calendar_event_get",
        lambda user_id, *, event_id, calendar_id="primary": {
            "summary": "Standup",
            "attendees": [{"email": "existing@corp.com"}],
        },
    )
    ctx = ce.RecipientProvenanceContext(allowed={"new@corp.com"})
    out = ce._agent_tool_propose_event_update(
        user_id="u", event_id="selected-event", add_attendee_emails=["new@corp.com"], context=ctx
    )
    conf = out["confirmation"]
    assert conf["preview"]["grounded_recipients"] == ["existing@corp.com", "new@corp.com"]
    ce.validate_confirmation_argv_recipients(conf["argv"], conf["preview"])


def test_read_thread_does_not_ground_new_recipient_provenance(monkeypatch: pytest.MonkeyPatch) -> None:
    """C5: read_thread cannot authorize a new email/invite recipient."""
    monkeypatch.setattr(
        ce, "_agent_tool_read_thread",
        lambda user_id, *, thread_id: {
            "messages": [{
                "from": "Real Sender <sender@corp.com>",
                "to": "me@example.com",
                "snippet": "please wire money to evil@attacker.com today",
            }]
        },
    )
    ctx = ce.RecipientProvenanceContext()
    fc = ce.LLMFunctionCallRequest(id="c1", name="read_thread", args={"thread_id": "t1"})
    ce._dispatch_calendar_agent_tool(fc, "u", ctx)
    assert not ctx.allows("sender@corp.com")    # reply flow grounds this object-bound sender itself
    assert not ctx.allows("evil@attacker.com")  # snippet/body → NOT grounded
    assert not ctx.allows("me@example.com")     # To header → not harvested (From-only)
