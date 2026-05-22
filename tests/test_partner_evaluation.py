import os
import tempfile
import unittest

from backend.core.evaluation import EvaluationFeedback, EvaluationStore, NasaTlxRating


class EvaluationStoreTests(unittest.TestCase):
    def test_add_and_summarize_feedback(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            store = EvaluationStore(db_path=db_path)
            store.add_feedback(
                EvaluationFeedback(
                    task_id="task-1",
                    ease_of_use=4,
                    trust=5,
                    productivity_gain=4,
                    mental_demand=2,
                    effort=2,
                    frustration=1,
                    notes="Strong meeting flow",
                )
            )

            summary = store.summarize_feedback()

            self.assertEqual(summary["count"], 1)
            self.assertEqual(summary["averages"]["trust"], 5.0)
            self.assertEqual(summary["averages"]["frustration"], 1.0)
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)

    def test_nasa_tlx_roundtrip(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            store = EvaluationStore(db_path=db_path)
            store.add_nasa_tlx(
                NasaTlxRating(
                    task_id="t-1",
                    mental_demand=45,
                    physical_demand=10,
                    temporal_demand=30,
                    performance=25,
                    effort=40,
                    frustration=15,
                    notes="after meeting task",
                )
            )
            summary = store.summarize_nasa_tlx()
            self.assertEqual(summary["count"], 1)
            self.assertEqual(summary["averages"]["mental_demand"], 45.0)
            self.assertGreater(summary["averages"]["mean_of_six"], 0.0)
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)


if __name__ == "__main__":
    unittest.main()
