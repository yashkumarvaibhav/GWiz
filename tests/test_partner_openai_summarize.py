import unittest

from backend.llm.openai_summarize import OpenAIDocumentSummarizer


class OpenAIDocumentSummarizerTests(unittest.TestCase):
    def test_summarize_uses_shared_schema_transport(self) -> None:
        def transport(payload: dict, api_key: str) -> dict:
            self.assertIn("text", payload)
            return {
                "output_text": (
                    '{"title":"Demo","summary":"Two sentences about the doc.",'
                    '"key_points":["Point A","Point B"]}'
                )
            }

        summarizer = OpenAIDocumentSummarizer(api_key="k", transport=transport)
        result = summarizer.summarize(
            document_label="thesis proposal",
            source_message="Please summarize before the meeting.",
            document_text="Long body text.",
        )

        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.title, "Demo")
        self.assertIn("sentences", result.summary)
        self.assertEqual(result.key_points, ["Point A", "Point B"])

    def test_summarize_returns_none_when_unconfigured(self) -> None:
        import os
        old_env = os.environ.pop("OPENAI_API_KEY", None)
        try:
            summarizer = OpenAIDocumentSummarizer(api_key="")
            self.assertIsNone(
                summarizer.summarize(document_label="x", source_message=None, document_text=None)
            )
        finally:
            if old_env is not None:
                os.environ["OPENAI_API_KEY"] = old_env


if __name__ == "__main__":
    unittest.main()
