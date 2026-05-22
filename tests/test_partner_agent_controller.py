import os
import unittest
import tempfile

from backend.core.agent_controller import AgentController
from backend.utils.api_wrapper import WorkspaceCLIWrapper
from backend.models.agent_models import CommandResult, DocumentSummarySuggestion
from backend.core.memory import SharedMemoryStore
from backend.core.telemetry import TelemetryLogger

def _raise_oserror(*args, **kwargs):
    raise OSError("Simulated CLI unavailable for AgentController tests")

class AgentControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._orig = WorkspaceCLIWrapper._default_executor
        WorkspaceCLIWrapper._default_executor = staticmethod(_raise_oserror)

    def tearDown(self) -> None:
        WorkspaceCLIWrapper._default_executor = self._orig

    def test_agent_responds_with_meeting_plan(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            controller = AgentController(
                telemetry=TelemetryLogger(db_path=db_path),
                memory=SharedMemoryStore(db_path=db_path),
            )

            response = controller.respond_to_email(
                "Please schedule a meeting with Rahul and Neha next week."
            )

            self.assertEqual(response["action_type"], "review_meeting_suggestions")
            self.assertTrue(response["suggestions"])
            
            # For generative LLM outputs, check structural type and presence rather than hardcoded words
            self.assertIsInstance(response["assistant_message"], str)
            self.assertGreater(len(response["assistant_message"]), 0)
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_execute_uses_mock_fallback_when_cli_is_unavailable(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            controller = AgentController(
                telemetry=TelemetryLogger(db_path=db_path),
                memory=SharedMemoryStore(db_path=db_path),
            )

            result = controller.execute_suggestion(
                "review_reminder",
                {"title": "Reminder: assignment", "reminder_at": "March 20, 2026"},
            )

            self.assertIsInstance(result, CommandResult)
            self.assertFalse(result.success)
            self.assertEqual(result.execution_layer, "mock")
            self.assertEqual(result.error_category, "mock_only")
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_agent_responds_with_meeting_plan_without_named_participants(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            controller = AgentController(
                telemetry=TelemetryLogger(db_path=db_path),
                memory=SharedMemoryStore(db_path=db_path),
            )

            response = controller.respond_to_email("Hey. Long time no see. Can we meet in this week?")

            self.assertEqual(response["intent"].intent_type, "schedule_meeting")
            self.assertEqual(response["action_type"], "review_meeting_suggestions")
            self.assertTrue(response["suggestions"])
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_review_action_is_logged(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            telemetry = TelemetryLogger(db_path=db_path)
            controller = AgentController(
                telemetry=telemetry,
                memory=SharedMemoryStore(db_path=db_path),
            )

            result = controller.log_review_action(
                task_id="task-123",
                action_type="review_meeting_suggestions",
                decision="reject",
            )

            self.assertEqual(result["decision"], "reject")
            summary = telemetry.summarize_by_name()
            self.assertGreaterEqual(summary.get("review_action", 0), 1)
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_task_summary_tracks_review_decisions(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            telemetry = TelemetryLogger(db_path=db_path)
            controller = AgentController(
                telemetry=telemetry,
                memory=SharedMemoryStore(db_path=db_path),
            )

            response = controller.respond_to_email(
                "Please schedule a meeting with Rahul and Neha next week."
            )
            task_id = response["task_id"]
            controller.log_review_action(task_id, "review_meeting_suggestions", "keep_reviewing")
            controller.log_review_action(task_id, "review_meeting_suggestions", "reject")

            summaries = telemetry.summarize_tasks()
            matching = [item for item in summaries if item["task_id"] == task_id]

            self.assertEqual(len(matching), 1)
            self.assertEqual(matching[0]["review_decisions"]["keep_reviewing"], 1)
            self.assertEqual(matching[0]["review_decisions"]["reject"], 1)
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_execute_can_send_reply_draft(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            controller = AgentController(
                telemetry=TelemetryLogger(db_path=db_path),
                memory=SharedMemoryStore(db_path=db_path),
            )

            result = controller.execute_suggestion(
                "review_reply_draft",
                {
                    "task_id": "task-123",
                    "to": "rahul@example.com",
                    "subject": "Re: Meeting scheduling",
                    "body": "How about tomorrow at 11?",
                },
            )

            self.assertFalse(result.success)
            self.assertEqual(result.execution_layer, "mock")
            self.assertEqual(result.parsed_payload["subject"], "Re: Meeting scheduling")
            self.assertEqual(result.error_category, "mock_only")
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_inbox_threads_groups_sample_inbox(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            controller = AgentController(
                telemetry=TelemetryLogger(db_path=db_path),
                memory=SharedMemoryStore(db_path=db_path),
            )
            threads = controller.list_inbox_threads()
            self.assertGreaterEqual(len(threads), 1)
            self.assertIn("thread_id", threads[0])
            self.assertIn("messages", threads[0])
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_execute_meeting_passes_invitees_to_calendar_service(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            controller = AgentController(
                telemetry=TelemetryLogger(db_path=db_path),
                memory=SharedMemoryStore(db_path=db_path),
            )
            captured: dict[str, object] = {}

            def fake_create_event(title: str, start: str, end: str, invitees=None):  # type: ignore[no-untyped-def]
                captured["title"] = title
                captured["start"] = start
                captured["end"] = end
                captured["invitees"] = invitees
                return CommandResult(
                    success=True,
                    command=["mock", "calendar-create-event"],
                    stdout="",
                    stderr="",
                    execution_layer="api",
                    parsed_payload={"title": title, "start": start, "end": end},
                )

            controller.calendar_service.create_event = fake_create_event  # type: ignore[method-assign]

            result = controller.execute_suggestion(
                "review_meeting_suggestions",
                {
                    "task_id": "task-123",
                    "title": "Project sync",
                    "start": "2026-03-16T11:00:00",
                    "end": "2026-03-16T11:30:00",
                    "invitees": "rahul@example.com, neha@example.com",
                },
            )

            self.assertTrue(result.success)
            self.assertEqual(captured["invitees"], ["rahul@example.com", "neha@example.com"])
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_agent_response_reports_availability_source(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            controller = AgentController(
                telemetry=TelemetryLogger(db_path=db_path),
                memory=SharedMemoryStore(db_path=db_path),
            )
            controller.calendar_service.list_availability = lambda **kwargs: ([], "cli")  # type: ignore[method-assign]

            response = controller.respond_to_email("Can we meet this week?")

            self.assertEqual(response["availability_source"], "mock")
            self.assertTrue(response["suggestions"])
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_agent_uses_live_docs_service_for_doc_links(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            controller = AgentController(
                telemetry=TelemetryLogger(db_path=db_path),
                memory=SharedMemoryStore(db_path=db_path),
            )
            controller.docs_service.summarize = lambda document_query, fallback_text=None: DocumentSummarySuggestion(  # type: ignore[method-assign]
                title="Live Doc",
                summary="Fetched from docs.",
                key_points=["Point one"],
            )

            response = controller.respond_to_email(
                "Please summarize https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz1234567890/edit"
            )

            self.assertEqual(response["action_type"], "review_document_summary")
            self.assertEqual(response["suggestions"][0].title, "Live Doc")
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_agent_prefills_reply_recipient_from_selected_sender(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            controller = AgentController(
                telemetry=TelemetryLogger(db_path=db_path),
                memory=SharedMemoryStore(db_path=db_path),
            )

            response = controller.respond_to_email(
                "Please schedule a meeting with Rahul next week.",
                inbox_context={"sender": "Rahul Kumar <rahul@example.com>"},
            )

            self.assertEqual(response["reply_recipient"], "rahul@example.com")
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)


if __name__ == "__main__":
    unittest.main()
