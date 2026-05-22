import os
import unittest

from backend.config.system_status import load_config, system_status


class ConfigTests(unittest.TestCase):
    def test_load_config_reflects_environment(self) -> None:
        old_openai = os.getenv("OPENAI_API_KEY")
        old_gemini = os.getenv("GEMINI_API_KEY")
        old_token = os.getenv("GOOGLE_WORKSPACE_ACCESS_TOKEN")
        old_flag = os.getenv("USE_LANGCHAIN_AGENT")
        try:
            os.environ["OPENAI_API_KEY"] = "test-key"
            os.environ["GEMINI_API_KEY"] = "gemini-key"
            os.environ["GOOGLE_WORKSPACE_ACCESS_TOKEN"] = "token"
            os.environ["USE_LANGCHAIN_AGENT"] = "false"

            config = load_config()

            self.assertTrue(config.openai_api_key_configured)
            self.assertTrue(config.gemini_api_key_configured)
            self.assertTrue(config.raw_api_token_configured)
            self.assertFalse(config.use_langchain_agent)
        finally:
            if old_openai is None:
                os.environ.pop("OPENAI_API_KEY", None)
            else:
                os.environ["OPENAI_API_KEY"] = old_openai
            if old_gemini is None:
                os.environ.pop("GEMINI_API_KEY", None)
            else:
                os.environ["GEMINI_API_KEY"] = old_gemini
            if old_token is None:
                os.environ.pop("GOOGLE_WORKSPACE_ACCESS_TOKEN", None)
            else:
                os.environ["GOOGLE_WORKSPACE_ACCESS_TOKEN"] = old_token
            if old_flag is None:
                os.environ.pop("USE_LANGCHAIN_AGENT", None)
            else:
                os.environ["USE_LANGCHAIN_AGENT"] = old_flag

    def test_system_status_exposes_execution_priority(self) -> None:
        status = system_status()
        self.assertEqual(status["workspace"]["execution_priority"], ["cli", "api", "mock"])


if __name__ == "__main__":
    unittest.main()
