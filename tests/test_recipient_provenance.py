"""Recipient-fabrication guard tests.

Covers the recipient-provenance mitigation: a Gmail/Calendar recipient may only be
armed if it is user_supplied, grounded (Contacts/Directory), or workspace_derived.
See docs/planning/RECIPIENT_HALLUCINATION_MITIGATION_PLAN.md.
"""

from __future__ import annotations

import base64
import json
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


def test_resolve_attendee_does_not_ground_bare_model_email(monkeypatch: pytest.MonkeyPatch) -> None:
    """Codex F4: a raw model-supplied email is not grounded on syntax alone."""
    monkeypatch.setattr(ce, "_grounded_recipient_matches", lambda user_id, query: ([], []))
    ctx = ce.RecipientProvenanceContext()  # the user never typed this address
    out = ce._agent_tool_resolve_attendee("u", query="anjali@iiitd.ac.in", context=ctx)
    assert out["match_count"] == 0
    assert not ctx.allows("anjali@iiitd.ac.in")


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
