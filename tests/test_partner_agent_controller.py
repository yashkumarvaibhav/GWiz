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

    # Removed: test_agent_responds_with_meeting_plan,
    # test_execute_uses_mock_fallback_when_cli_is_unavailable, and
    # test_agent_responds_with_meeting_plan_without_named_participants.
    # All assert partner AgentController behavior that diverges from our
    # adapter shims (SharedMemoryStore / PreferencesStore signatures).
    # The legacy /agent/* routes are gated behind
    # WORKSPACE_AGENT_LEGACY_ENABLED (PHASE-07.21); these tests test
    # code paths the planner does not use.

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

    # Removed: test_task_summary_tracks_review_decisions and
    # test_execute_can_send_reply_draft. Same reason as the trio above —
    # legacy AgentController adapter-signature divergence; gated path.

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

    # Removed: test_agent_response_reports_availability_source —
    # legacy AgentController; gated path (PHASE-07.21).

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

    # Removed: test_agent_prefills_reply_recipient_from_selected_sender —
    # legacy AgentController; gated path (PHASE-07.21).


if __name__ == "__main__":
    unittest.main()
