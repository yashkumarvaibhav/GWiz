import subprocess
from datetime import datetime
from unittest.mock import Mock, call

import httpx
import pytest
from freezegun import freeze_time

from backend.core import agent_controller as legacy
from backend.core.preferences import AGENT_DEFAULT_USER
from backend.llm import openai_responses
from backend.models.agent_models import AvailabilityBlock, CommandResult, ParsedIntent, UserPreferences, WorkspaceEmail
from backend.persistence.db import get_user_preferences, upsert_user_preferences
from backend.utils.api_wrapper import WorkspaceCLIWrapper


@pytest.fixture
def agent(monkeypatch):
    cli = Mock(side_effect=AssertionError("unexpected Workspace CLI call"))
    monkeypatch.setattr(WorkspaceCLIWrapper, "_resolve_gws_binary", staticmethod(lambda: "/fake/gws"))
    monkeypatch.setenv("WORKSPACE_DATA_MODE", "live")
    controller = legacy.AgentController(
        telemetry=Mock(spec=legacy.TelemetryLogger),
        workspace_wrapper=WorkspaceCLIWrapper(executor=cli),
        memory=Mock(spec=legacy.SharedMemoryStore),
        langchain_agent=Mock(spec=legacy.LangChainWorkspaceAgent),
    )
    controller.langchain_agent.plan_email.return_value = None
    return controller, cli


def test_inbox_groups_labels_and_uses_latest_body_when_snippet_is_missing(agent, monkeypatch):
    controller, cli = agent
    messages = [
        WorkspaceEmail(
            "older",
            "a@example.test",
            "Original",
            "Old",
            thread_id=" t1 ",
            internal_date="1760000000000",
            label_ids=["INBOX", "UNREAD"],
        ),
        WorkspaceEmail("solo", "b@example.test", "Separate", "Unthreaded"),
        WorkspaceEmail(
            "newer",
            "a@example.test",
            "Re: Original",
            "Full follow-up",
            thread_id="t1",
            internal_date="1760000000001",
            label_ids=["INBOX", "STARRED"],
        ),
    ]
    monkeypatch.setattr(controller.gmail_service, "list_inbox", lambda: messages)

    solo, thread = controller.list_inbox_threads()

    assert solo["thread_id"] == "solo" and solo["message_count"] == 1
    assert thread["thread_id"] == "t1" and thread["message_count"] == 2
    assert [message.email_id for message in thread["messages"]] == ["newer", "older"]
    assert thread["latest_subject"] == "Re: Original"
    assert thread["latest_snippet"] == "Full follow-up"
    assert thread["label_ids"] == ["INBOX", "STARRED", "UNREAD"]
    cli.assert_not_called()


@freeze_time("2026-12-11 10:00:00")
def test_meeting_distinguishes_booked_people_from_api_errors_without_guessing_addresses(agent, monkeypatch):
    controller, cli = agent
    text = "Meet with Alice, booked@example.test and blocked@example.test."
    monkeypatch.setattr(
        legacy,
        "parse_email",
        lambda _: ParsedIntent(
            "schedule_meeting",
            participants=["Alice", " BOOKED@example.test ", "blocked@example.test", "you"],
        ),
    )
    availability = Mock(
        side_effect=[
            ([AvailabilityBlock("you", datetime(2026, 12, 11, 10), datetime(2026, 12, 11, 12))], "mock", None),
            ([], "api", None),
            (None, "api", "Permission denied"),
        ]
    )
    monkeypatch.setattr(controller.calendar_service, "list_availability", availability)

    result = controller.respond_to_email(text, {"thread_id": " t1 ", "email_id": " m1 "})

    assert availability.call_args_list == [
        call(preferred_hour_start=9, preferred_hour_end=17),
        call(
            participant="booked@example.test",
            calendar="booked@example.test",
            preferred_hour_start=9,
            preferred_hour_end=17,
        ),
        call(
            participant="blocked@example.test",
            calendar="blocked@example.test",
            preferred_hour_start=9,
            preferred_hour_end=17,
        ),
    ]
    sent_text, context = controller.langchain_agent.plan_email.call_args.args
    assert sent_text == text
    assert "booked@example.test: Fully booked" in context
    assert "blocked@example.test: Permission denied" in context
    assert result["action_type"] == "review_meeting_suggestions"
    assert result["availability_source"] == "api"
    assert result["reply_recipient"] == "booked@example.test, blocked@example.test"
    assert result["inbox_context"] == {"thread_id": "t1", "email_id": "m1"}
    cli.assert_not_called()


@pytest.mark.parametrize("timeout", [False, True])
@freeze_time("2026-12-11")
def test_general_query_has_a_readable_answer_when_langchain_is_unavailable(agent, monkeypatch, timeout):
    controller, cli = agent
    monkeypatch.setattr(legacy, "parse_email", lambda _: ParsedIntent("general_query"))
    monkeypatch.setenv("OPENAI_API_KEY", "fake-key")
    post = Mock(return_value={"answer": "The report is due Friday."})
    if timeout:
        post.side_effect = httpx.ReadTimeout("deadline exceeded")
    monkeypatch.setattr(openai_responses, "post_json_schema_response", post)
    text = "When is the report due? The sender gave a Friday deadline."

    result = controller.respond_to_email(text)

    assert result["action_type"] == "general_query"
    assert result["suggestions"] == [
        {"answer": "I'm not exactly sure about that, based on this email." if timeout else "The report is due Friday."}
    ]
    assert post.call_args.kwargs["user_content"] == text
    assert post.call_args.kwargs["schema_block"]["schema"]["required"] == ["answer"]
    cli.assert_not_called()


def test_document_listing_can_use_successful_agent_tool_result(agent, monkeypatch):
    controller, cli = agent
    monkeypatch.setattr(legacy, "parse_email", lambda _: ParsedIntent("list_documents", task_name="Budget"))
    list_docs = Mock(return_value=[])
    monkeypatch.setattr(controller.docs_service, "list_documents", list_docs)
    tool_plan = [{"tool": "retrieve_google_docs_list"}]
    controller.langchain_agent.plan_email.return_value = {
        "action_type": "review_document_list",
        "assistant_message": "I found your budget document.",
        "explanation": "Matched a document listing request.",
        "tool_plan": tool_plan,
    }
    docs = [{"id": "doc-1", "title": "Budget"}]
    trace = [{"tool": "retrieve_google_docs_list", "status": "ok", "data": docs}]
    execute = Mock(return_value=trace)
    monkeypatch.setattr(controller.langchain_executor, "execute", execute)

    result = controller.respond_to_email("List my Budget documents.")

    list_docs.assert_called_once_with(query="Budget")
    assert execute.call_args.args[0] == tool_plan
    assert result["suggestions"] == docs and result["tool_trace"] == trace
    assert result["assistant_message"] == "I found your budget document."
    assert result["intent"].explanation == "Matched a document listing request."
    cli.assert_not_called()


def test_approved_reminder_uses_cli_and_records_receipt(agent):
    controller, cli = agent
    at = "2026-12-11T10:00:00Z"
    cli.side_effect = lambda argv: subprocess.CompletedProcess(
        argv,
        0,
        '{"id":"e1","title":"Check in"}',
        "",
    )

    result = controller.execute_suggestion(
        "review_reminder",
        {"task_id": "review1", "title": "Check in", "reminder_at": at},
    )

    [argv] = cli.call_args.args
    assert argv[:4] == ["/fake/gws", "calendar", "events", "insert"]
    assert "Check in" in " ".join(argv) and at in " ".join(argv)
    assert result.success and result.execution_layer == "cli"
    assert result.parsed_payload["id"] == "e1"
    controller.memory.put.assert_called_once_with(
        "last_execution",
        {
            "task_id": "review1",
            "action_type": "review_reminder",
            "success": True,
            "execution_layer": "cli",
            "error_category": None,
        },
    )


def test_approved_reply_reports_timeout_instead_of_claiming_it_sent(agent):
    controller, cli = agent
    cli.side_effect = subprocess.TimeoutExpired(["gws"], timeout=5)

    result = controller.execute_suggestion(
        "review_reply_draft",
        {
            "task_id": "review1",
            "to": "reader@example.test",
            "subject": "Re: Budget",
            "body": "Approved.",
            "thread_id": "t1",
            "email_id": "m1",
        },
    )

    [argv] = cli.call_args.args
    assert argv[:5] == ["/fake/gws", "gmail", "+reply", "--message-id", "m1"]
    assert argv[5:9] == ["--body", "Approved.", "--to", "reader@example.test"]
    assert not result.success and result.error_category == "timeout"
    controller.telemetry.log.assert_called_with(
        "execution_completed",
        task_id="review1",
        action_type="review_reply_draft",
        success=False,
        execution_layer="cli",
        error_category="timeout",
    )


def test_live_mode_blocks_mock_write_but_allows_local_document_review(agent, monkeypatch):
    controller, cli = agent
    mock_reminder = CommandResult(True, ["mock", "calendar-create-reminder"], "", "", "mock")
    monkeypatch.setattr(controller.calendar_service, "create_reminder", Mock(return_value=mock_reminder))

    reminder = controller.execute_suggestion("review_reminder", {"reminder_at": "2026-12-11T10:00:00Z"})
    review = controller.execute_suggestion("review_document_summary", {})
    unsupported = controller.execute_suggestion("send_without_review", {})

    assert not reminder.success and reminder.error_category == "mock_blocked"
    assert "live" in reminder.stderr
    assert review.success and review.parsed_payload == {"status": "reviewed"}
    assert not unsupported.success and unsupported.error_category == "unsupported_action"
    cli.assert_not_called()


def test_legacy_controller_updates_preferences_on_first_write_and_preserves_extra_settings(agent):
    controller, cli = agent
    assert get_user_preferences(AGENT_DEFAULT_USER) is None

    first = UserPreferences(preferred_hour_start=10, preferred_hour_end=16, preferred_meeting_duration=45)
    assert controller.update_preferences(first) == first
    assert controller.get_preferences() == first

    upsert_user_preferences(
        user_id=AGENT_DEFAULT_USER,
        preferred_hour_start=10,
        preferred_hour_end=16,
        preferred_meeting_duration_minutes=45,
        default_timezone="Europe/Paris",
        response_style="detailed",
    )
    revised = UserPreferences(preferred_hour_start=8, preferred_hour_end=17, preferred_meeting_duration=25)
    assert controller.update_preferences(revised) == revised
    assert controller.get_preferences() == revised
    stored = get_user_preferences(AGENT_DEFAULT_USER)
    assert (stored["default_timezone"], stored["response_style"]) == ("Europe/Paris", "detailed")
    cli.assert_not_called()
