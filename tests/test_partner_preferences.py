import os
import tempfile
import unittest

from backend.models.agent_models import UserPreferences
from backend.core.preferences import PreferencesStore


class PreferencesStoreTests(unittest.TestCase):
    def test_put_and_get_preferences(self) -> None:
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            store = PreferencesStore(db_path=db_path)
            store.put(UserPreferences(preferred_hour_start=10, preferred_hour_end=18, preferred_meeting_duration=45))

            preferences = store.get()

            self.assertEqual(preferences.preferred_hour_start, 10)
            self.assertEqual(preferences.preferred_hour_end, 18)
            self.assertEqual(preferences.preferred_meeting_duration, 45)
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)


if __name__ == "__main__":
    unittest.main()
