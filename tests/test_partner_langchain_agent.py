import unittest
import os
import tempfile

from backend.core.agent_controller import AgentController
from backend.utils.api_wrapper import WorkspaceCLIWrapper
from backend.langchain.langchain_agent import LangChainWorkspaceAgent, get_langchain_capabilities
from backend.core.memory import SharedMemoryStore
from backend.core.telemetry import TelemetryLogger

def _raise_oserror(*args, **kwargs):
    raise OSError("Simulated CLI")

class LangChainAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self._orig = WorkspaceCLIWrapper._default_executor
        WorkspaceCLIWrapper._default_executor = staticmethod(_raise_oserror)

    def tearDown(self) -> None:
        WorkspaceCLIWrapper._default_executor = self._orig

    def test_capabilities_are_reported(self) -> None:
        capabilities = get_langchain_capabilities()
        self.assertIn("available", capabilities)
        self.assertIn("requires_env", capabilities)

    def test_agent_runner_can_enrich_response_with_tool_plan(self) -> None:
        def runner(payload: dict) -> dict:
            return {
                "intent_type": "schedule_meeting",
                "action_type": "review_meeting_suggestions",
                "participants": ["Rahul", "Neha"],
                "requested_time": "next week",
                "deadline_date": "",
                "task_name": "",
                "confidence": 0.9,
                "assistant_message": "LangChain planned the meeting flow.",
                "explanation": "LangChain inferred a scheduling workflow.",
                "tool_plan": ["parse_email", "find_common_slots", "draft_reply"],
            }

        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            controller = AgentController(
                telemetry=TelemetryLogger(db_path=db_path),
                memory=SharedMemoryStore(db_path=db_path),
                langchain_agent=LangChainWorkspaceAgent(runner=runner),
            )

            response = controller.respond_to_email(
                "Please schedule a meeting with Rahul and Neha next week."
            )

            self.assertEqual(response["tool_plan"], ["parse_email", "find_common_slots", "draft_reply"])
            self.assertEqual(response["assistant_message"], "LangChain planned the meeting flow.")
            self.assertEqual(
                [step["tool"] for step in response["tool_trace"]],
                ["parse_email", "find_common_slots", "draft_reply"],
            )
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)


if __name__ == "__main__":
    unittest.main()
