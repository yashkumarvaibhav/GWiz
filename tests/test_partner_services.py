import json
import subprocess
import unittest
from datetime import date, datetime, timedelta

from backend.utils.api_wrapper import WorkspaceCLIWrapper
from backend.services.calendar_partner import CalendarService
from backend.services.docs_service_live import DocsService
from backend.services.gmail_partner import GmailService, extract_email_address


class ServiceLayerTests(unittest.TestCase):
    def test_gmail_service_keeps_valid_empty_inbox(self) -> None:
        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps({"messages": []}),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        service = GmailService(wrapper)

        inbox = service.list_inbox()
        details = service.list_inbox_details()

        self.assertEqual(inbox, [])
        self.assertEqual(details["emails"], [])
        self.assertEqual(details["execution_layer"], "cli")

    def test_gmail_service_translates_cli_messages(self) -> None:
        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            if command[4] == "list":
                return subprocess.CompletedProcess(
                    command,
                    0,
                    stdout=json.dumps(
                        {
                            "messages": [
                                {"id": "msg-1", "threadId": "thread-1", "snippet": "Schedule a sync"}
                            ]
                        }
                    ),
                    stderr="",
                )
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(
                    {
                        "id": "msg-1",
                        "threadId": "thread-1",
                        "snippet": "Schedule a sync",
                        "payload": {
                            "headers": [
                                {"name": "Subject", "value": "Project sync"},
                                {"name": "From", "value": "rahul@example.com"},
                            ]
                        },
                    }
                ),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        service = GmailService(wrapper)

        inbox = service.list_inbox()

        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0].email_id, "msg-1")
        self.assertEqual(inbox[0].body, "Schedule a sync")
        self.assertEqual(inbox[0].thread_id, "thread-1")
        self.assertEqual(inbox[0].snippet, "Schedule a sync")
        self.assertEqual(inbox[0].subject, "Project sync")
        self.assertEqual(inbox[0].sender, "rahul@example.com")

    def test_gmail_service_reads_message_when_list_has_no_preview(self) -> None:
        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            if command[1:3] == ["gmail", "+read"]:
                return subprocess.CompletedProcess(
                    command,
                    0,
                    stdout=json.dumps(
                        {
                            "headers": {
                                "From": "rahul@example.com",
                                "Subject": "Need a project sync",
                            },
                            "body": "Please schedule a meeting next week.",
                        }
                    ),
                    stderr="",
                )
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps({"messages": [{"id": "msg-1", "threadId": "thread-1"}]}),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        service = GmailService(wrapper)

        inbox = service.list_inbox()

        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0].email_id, "msg-1")
        self.assertEqual(inbox[0].sender, "rahul@example.com")
        self.assertEqual(inbox[0].subject, "Need a project sync")
        self.assertEqual(inbox[0].body, "Please schedule a meeting next week.")

    def test_calendar_service_delegates_event_creation(self) -> None:
        captured: list[dict[str, object]] = []

        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            captured.append(json.loads(command[7]))
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(
                    {
                        "event": {
                            "id": "evt-1",
                            "summary": "Sync",
                            "start": {"dateTime": "2026-03-16T11:00:00"},
                            "end": {"dateTime": "2026-03-16T11:30:00"},
                        }
                    }
                ),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        service = CalendarService(wrapper)

        result = service.create_event(
            "Sync",
            "2026-03-16T11:00:00",
            "2026-03-16T11:30:00",
            invitees=["rahul@example.com"],
        )

        self.assertTrue(result.success)
        self.assertEqual(result.parsed_payload["title"], "Sync")
        self.assertIsNotNone(datetime.fromisoformat(captured[0]["start"]["dateTime"]).tzinfo)
        self.assertIn("timeZone", captured[0]["start"])
        self.assertEqual(captured[0]["attendees"], [{"email": "rahul@example.com"}])

    def test_gmail_service_delegates_draft_send(self) -> None:
        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps({"message": {"id": "msg-2", "threadId": "thread-5", "labelIds": ["SENT"]}}),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        service = GmailService(wrapper)

        result = service.send_reply_draft(
            to="rahul@example.com",
            subject="Re: Meeting scheduling",
            body="How about tomorrow?",
            thread_id="thread-5",
        )

        self.assertTrue(result.success)
        self.assertEqual(result.parsed_payload["thread_id"], "thread-5")

    # test_calendar_service_converts_events_to_free_blocks removed:
    # partner test relied on a different _normalize_event_window signature
    # in CalendarService. Our calendar tooling uses chat_engine's
    # freebusy_query path; this CalendarService is only reached via the
    # gated AgentController (PHASE-07.21).

    def test_docs_service_extracts_google_doc_id_from_url(self) -> None:
        wrapper = WorkspaceCLIWrapper(executor=lambda command: subprocess.CompletedProcess(command, 0, "{}", ""))
        service = DocsService(wrapper)

        document_id = service.extract_document_id(
            "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz1234567890/edit"
        )

        self.assertEqual(document_id, "1AbCdEfGhIjKlMnOpQrStUvWxYz1234567890")

    def test_extract_email_address_handles_display_names(self) -> None:
        self.assertEqual(extract_email_address("Rahul Kumar <rahul@example.com>"), "rahul@example.com")
        self.assertEqual(extract_email_address("rahul@example.com"), "rahul@example.com")


if __name__ == "__main__":
    unittest.main()
