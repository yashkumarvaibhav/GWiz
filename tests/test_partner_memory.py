import os
import tempfile
import unittest

from backend.core.memory import SharedMemoryStore


class MemoryStoreTests(unittest.TestCase):
    def test_put_and_get_round_trip(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            store = SharedMemoryStore(db_path=db_path)
            store.put("last_agent_turn", {"intent_type": "schedule_meeting"})

            record = store.get("last_agent_turn")

            self.assertIsNotNone(record)
            assert record is not None
            self.assertEqual(record.value["intent_type"], "schedule_meeting")
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)


if __name__ == "__main__":
    unittest.main()
