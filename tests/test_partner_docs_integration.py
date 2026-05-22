import json
import subprocess
import unittest

from backend.utils.api_wrapper import WorkspaceCLIWrapper
from backend.services.docs_service_live import DocsService


class DocsIntegrationTests(unittest.TestCase):
    def test_docs_wrapper_parses_google_docs_shape(self) -> None:
        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(
                    {
                        "documentId": "doc-1",
                        "title": "Project Brief",
                        "body": {
                            "content": [
                                {
                                    "paragraph": {
                                        "elements": [
                                            {"textRun": {"content": "Project overview. "}},
                                            {"textRun": {"content": "Timeline and milestones."}},
                                        ]
                                    }
                                }
                            ]
                        },
                    }
                ),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        result = wrapper.get_document("doc-1")

        self.assertTrue(result.success)
        self.assertEqual(result.parsed_payload["title"], "Project Brief")
        self.assertIn("Project overview", result.parsed_payload["content"])

    def test_docs_service_can_summarize_fetched_document(self) -> None:
        def executor(command: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(
                    {
                        "documentId": "doc-1",
                        "title": "Project Brief",
                        "body": {
                            "content": [
                                {
                                    "paragraph": {
                                        "elements": [
                                            {
                                                "textRun": {
                                                    "content": (
                                                        "Project overview. Timeline and milestones. Risks and mitigations."
                                                    )
                                                }
                                            }
                                        ]
                                    }
                                }
                            ]
                        },
                    }
                ),
                stderr="",
            )

        wrapper = WorkspaceCLIWrapper(executor=executor)
        service = DocsService(wrapper)
        summary = service.summarize_document_id("doc-1")

        self.assertTrue(summary.title)
        self.assertIsInstance(summary.title, str)
        self.assertTrue(summary.summary)


if __name__ == "__main__":
    unittest.main()
