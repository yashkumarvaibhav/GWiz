from __future__ import annotations

import threading
from weakref import WeakValueDictionary


class SessionLock:
    """Weakrefable context manager around an RLock."""

    __slots__ = ("_lock", "__weakref__")

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def __enter__(self):
        return self._lock.__enter__()

    def __exit__(self, exc_type, exc, tb):
        return self._lock.__exit__(exc_type, exc, tb)


# Per-session re-entrant locks serialize transcript mutation endpoints without
# leaking one lock per historical session forever. WeakValueDictionary values
# are SessionLock wrappers so this remains safe across lock implementations.
_session_locks: WeakValueDictionary[str, SessionLock] = WeakValueDictionary()
_session_locks_creation_lock = threading.Lock()


def get_session_lock(session_id: str) -> SessionLock:
    with _session_locks_creation_lock:
        lock = _session_locks.get(session_id)
        if lock is None:
            lock = SessionLock()
            _session_locks[session_id] = lock
        return lock
