"""LangGraph SqliteSaver lifecycle + global saver lock.

Phase 7 M2.1. See PHASE_7_PLAN_V3.md §J.2 and DECISIONS_LOG PHASE-07.24.

Design:
- One shared sqlite3.Connection opened at app lifespan start, held open
  for the app's lifetime. Closing/reopening per request would defeat
  the connection's prepared-statement cache and add latency.
- The connection points at the SAME workspace-chat.db file the rest of
  the app uses, so checkpoint tables live alongside our domain tables.
  No second DB file in production.
- Connection PRAGMAs: journal_mode=WAL (readers don't block writers),
  busy_timeout=5000 (give SQLite up to 5s to acquire a lock before
  raising), synchronous=NORMAL (durability vs throughput trade-off
  suitable for a single-instance app), check_same_thread=False
  (required because FastAPI threadpool dispatches sync routes across
  threads).
- _saver_lock: GLOBAL threading.Lock around all saver / graph operations.
  Required because the shared sqlite3.Connection is not thread-safe even
  with WAL — checkpoint operations are multi-statement transactions
  (put + put_writes) that must complete atomically. Coarse lock; fine
  for accuracy-first single-instance deployment. Per-request connections
  are the obvious future optimization.

Lock acquisition order rule (must not deviate):
  1. Per-session RLock from api/sessions.py    (outer)
  2. _saver_lock from this module               (inner)
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from collections.abc import Iterator
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver

from backend.config.config import get_settings


# Module-private state. setup() must run once before get_checkpointer() works.
_conn: sqlite3.Connection | None = None
_saver: SqliteSaver | None = None
_saver_lock: threading.Lock = threading.Lock()


def setup_saver() -> SqliteSaver:
    """Initialize the shared SqliteSaver. Idempotent — calling twice is safe.

    Called from the FastAPI lifespan hook (backend/main.py). Holds the
    saver lock during setup to make initialization itself thread-safe in
    the unlikely case that two startup paths race (e.g., tests).
    """
    global _conn, _saver
    with _saver_lock:
        if _saver is not None:
            return _saver

        settings = get_settings()
        settings.database_path.parent.mkdir(parents=True, exist_ok=True)

        conn = sqlite3.connect(
            str(settings.database_path),
            check_same_thread=False,
            isolation_level=None,  # autocommit; SqliteSaver manages txns explicitly
        )
        # WAL: concurrent reads + serialized writes. busy_timeout: give SQLite
        # 5s to wait on a write lock before raising. NORMAL synchronous:
        # durable enough for single-instance app; trades fsync frequency for
        # throughput.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")

        saver = SqliteSaver(conn)
        saver.setup()  # creates checkpoints + writes tables (older versions used checkpoint_writes)
        _conn = conn
        _saver = saver
        return saver


def teardown_saver() -> None:
    """Close the shared connection. Called from the FastAPI lifespan exit
    path. Safe to call repeatedly.
    """
    global _conn, _saver
    with _saver_lock:
        if _conn is not None:
            try:
                _conn.close()
            finally:
                _conn = None
                _saver = None


def get_checkpointer() -> SqliteSaver:
    """Return the shared saver.

    Callers MUST hold the global saver lock (via `with saver_lock(): ...`)
    while invoking any saver method or any graph method that drives the
    saver (graph.invoke, graph.stream).

    Raises RuntimeError if setup_saver() hasn't run yet.
    """
    if _saver is None:
        raise RuntimeError(
            "SqliteSaver is not initialized. Call setup_saver() from the "
            "FastAPI lifespan hook before invoking the planner."
        )
    return _saver


@contextmanager
def saver_lock() -> Iterator[None]:
    """Context manager around the global saver lock.

    Usage:
        with saver_lock():
            result = graph.invoke(state, config=...)

    Per acquisition order rule: enter THIS lock AFTER the per-session
    RLock. Never the other way.
    """
    with _saver_lock:
        yield


def _reset_for_tests() -> None:
    """Test-only escape hatch. Forces re-initialization on next setup_saver().

    Production code must not call this. Test fixtures use it to ensure a
    clean saver state per test (otherwise a previous test's in-memory or
    on-disk DB pointer would leak).
    """
    global _conn, _saver
    with _saver_lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
        _conn = None
        _saver = None
