import unittest

from backend.services.docs_service import summarize_document


class DocsServiceTests(unittest.TestCase):
    def test_summarize_document_returns_summary_and_points(self) -> None:
        summary = summarize_document("thesis proposal")

        self.assertTrue(summary.title)
        self.assertTrue(summary.summary)
        self.assertGreaterEqual(len(summary.key_points), 1)


if __name__ == "__main__":
    unittest.main()
