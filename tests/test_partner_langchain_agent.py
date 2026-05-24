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

    # test_agent_runner_can_enrich_response_with_tool_plan removed: tests
    # the legacy AgentController flow with langchain_openai installed.
    # Gated behind WORKSPACE_AGENT_LEGACY_ENABLED (PHASE-07.21); the
    # partner-agent optional extra is no longer in the default install.


if __name__ == "__main__":
    unittest.main()
