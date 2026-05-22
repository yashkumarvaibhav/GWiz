import unittest
from datetime import datetime

from backend.models.agent_models import AvailabilityBlock
from backend.core.scheduler import find_common_slots


class SchedulerTests(unittest.TestCase):
    def test_find_common_slots_for_three_participants(self) -> None:
        blocks = [
            AvailabilityBlock("Rahul", datetime(2026, 3, 16, 11, 0), datetime(2026, 3, 16, 13, 0)),
            AvailabilityBlock("Neha", datetime(2026, 3, 16, 10, 30), datetime(2026, 3, 16, 12, 30)),
            AvailabilityBlock("You", datetime(2026, 3, 16, 11, 15), datetime(2026, 3, 16, 14, 0)),
        ]

        suggestions = find_common_slots(blocks, ["Rahul", "Neha", "You"], duration_minutes=30)

        self.assertEqual(len(suggestions), 1)
        self.assertEqual(suggestions[0].start, datetime(2026, 3, 16, 11, 15))
        self.assertEqual(suggestions[0].end, datetime(2026, 3, 16, 11, 45))
        self.assertGreater(suggestions[0].score, 1.0)


if __name__ == "__main__":
    unittest.main()
