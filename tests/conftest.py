"""Root test fixtures.

Hermetic DB for the whole suite. Many tests exercise code paths that
touch SQLite indirectly — e.g. `_handle_llm_turn` builds the system
instruction via `_render_memory_snapshot` → `get_user_preferences`,
which reads the `user_preferences` table. Without an initialised DB
those tests raise `no such table: user_preferences`.

This passed locally only because the dev box had a populated
`data/workspace-chat.db`; in CI (a clean checkout) the table doesn't
exist and the tests failed. The autouse fixture below points every
test at a fresh, schema-initialised temp DB so the suite is hermetic
and CI-safe regardless of any dev DB on disk.

Tests that need their own DB (e.g. tests/agents/test_plan_execute_progress.py's
`temp_db`) still work: their explicit fixture re-monkeypatches
`database_path` after this autouse fixture runs, so the more specific
path wins. Tests that seed rows do so against their own DB.

Why DATABASE_PATH env rather than monkeypatching `settings.database_path`
directly: several test-file fixtures call `get_settings.cache_clear()`
in their own setup (e.g. test_agent_legacy_gate.py's _reset_legacy_flag).
A cache clear rebuilds the Settings object and would discard an
instance-level attribute monkeypatch — silently re-pointing the DB at
the real default path. Setting the env var makes the temp path survive
any number of cache clears for the duration of the test.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from backend.config.config import get_settings
from backend.persistence.db import initialize_database


@pytest.fixture(autouse=True)
def _hermetic_db(monkeypatch: pytest.MonkeyPatch):
    # TemporaryDirectory (not mkdtemp) so the per-test DB dir is removed
    # on teardown. This fixture is autouse — mkdtemp would leak one
    # directory per test, i.e. hundreds across a full run (Copilot review).
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        # DATABASE_PATH maps to Settings.database_path and survives
        # get_settings.cache_clear() (which test-file fixtures sometimes call).
        monkeypatch.setenv("DATABASE_PATH", str(db_path))
        get_settings.cache_clear()
        initialize_database()
        yield db_path
        get_settings.cache_clear()
