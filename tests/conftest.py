"""Isolated SQLite databases for tests that reach persistence directly or indirectly."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import pytest

from backend.config.config import Settings, get_settings
from backend.persistence.db import initialize_database


@pytest.fixture(scope="session")
def _database_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Run the real schema and migrations once per pytest worker."""
    path = tmp_path_factory.mktemp("db-template") / "template.db"
    try:
        with pytest.MonkeyPatch.context() as template_env:
            template_env.setenv("DATABASE_PATH", str(path))
            get_settings.cache_clear()
            initialize_database()
    finally:
        get_settings.cache_clear()
    return path


@pytest.fixture(autouse=True)
def temp_db(
    _database_template: Path, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Path]:
    """Open a private schema-only copy for each test and clean up its files."""
    with TemporaryDirectory(dir=tmp_path_factory.getbasetemp()) as tmpdir:
        path = Path(tmpdir) / "test.db"
        copyfile(_database_template, path)
        try:
            with pytest.MonkeyPatch.context() as test_env:
                # The path must survive settings cache clears by other fixtures.
                test_env.setenv("DATABASE_PATH", str(path))
                get_settings.cache_clear()
                yield path
        finally:
            get_settings.cache_clear()


@pytest.fixture
def temp_db_and_saver(temp_db: Path) -> Iterator[Settings]:
    """Run the real planner and checkpointer against the test's DB copy."""
    from backend.agents import planner, saver

    saver._reset_for_tests()
    planner._reset_for_tests()
    try:
        saver.setup_saver()
        yield get_settings()
    finally:
        planner._reset_for_tests()
        saver._reset_for_tests()
