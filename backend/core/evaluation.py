"""SQLite-backed store for user-feedback evaluation + NASA-TLX workload ratings.

Ported from partner's backend/core/evaluation.py. Adapted to use our shared
get_settings().database_path rather than a separate workspace_assistant.db.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from collections.abc import Callable

from backend.config.config import get_settings


@dataclass(slots=True)
class EvaluationFeedback:
    task_id: str
    ease_of_use: int
    trust: int
    productivity_gain: int
    mental_demand: int
    effort: int
    frustration: int
    notes: str = ""
    user_id: str = ""
    session_id: str = ""


@dataclass(slots=True)
class NasaTlxRating:
    """NASA-TLX style workload ratings on a 0–100 scale (study workflow)."""

    task_id: str
    mental_demand: int
    physical_demand: int
    context_switching: int
    temporal_demand: int
    performance: int
    effort: int
    frustration: int
    notes: str = ""
    user_id: str = ""
    session_id: str = ""
    timestamp: str = ""


class EvaluationStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        if db_path is None:
            db_path = get_settings().database_path
        self._db_path = Path(db_path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path)

    def _initialize(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS evaluation_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    ease_of_use INTEGER NOT NULL,
                    trust INTEGER NOT NULL,
                    productivity_gain INTEGER NOT NULL,
                    mental_demand INTEGER NOT NULL,
                    effort INTEGER NOT NULL,
                    frustration INTEGER NOT NULL,
                    notes TEXT NOT NULL,
                    user_id TEXT,
                    session_id TEXT
                )
                """
            )
            feedback_columns = {row[1] for row in connection.execute("PRAGMA table_info(evaluation_feedback)")}
            if "user_id" not in feedback_columns:
                connection.execute("ALTER TABLE evaluation_feedback ADD COLUMN user_id TEXT")
            if "session_id" not in feedback_columns:
                connection.execute("ALTER TABLE evaluation_feedback ADD COLUMN session_id TEXT")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS nasa_tlx_ratings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    user_id TEXT,
                    session_id TEXT,
                    timestamp TEXT,
                    mental_demand INTEGER NOT NULL,
                    physical_demand INTEGER NOT NULL,
                    temporal_demand INTEGER NOT NULL,
                    performance INTEGER NOT NULL,
                    effort INTEGER NOT NULL,
                    frustration INTEGER NOT NULL,
                    notes TEXT NOT NULL
                )
                """
            )
            # Defensive schema upgrades for the NASA-TLX columns that partner
            # added in later commits — pre-existing DBs may lack them.
            for col_def in [
                "user_id TEXT",
                "session_id TEXT",
                "timestamp TEXT",
                "context_switching INTEGER DEFAULT 0",
            ]:
                try:
                    connection.execute(f"ALTER TABLE nasa_tlx_ratings ADD COLUMN {col_def}")
                except sqlite3.OperationalError:
                    pass
            connection.commit()

    @staticmethod
    def _check_session(connection: sqlite3.Connection, user_id: str, session_id: str) -> None:
        # Serialize the session check and insert against logout and account deletion.
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute(
            "SELECT 1 FROM web_sessions WHERE id = ? AND user_id = ?", (session_id, user_id)
        ).fetchone() is None:
            raise LookupError("Session expired")

    def add_feedback(self, feedback: EvaluationFeedback, *, require_session: bool = False) -> EvaluationFeedback:
        with closing(self._connect()) as connection:
            if require_session:
                self._check_session(connection, feedback.user_id, feedback.session_id)
            connection.execute(
                """
                INSERT INTO evaluation_feedback (
                    task_id, ease_of_use, trust, productivity_gain,
                    mental_demand, effort, frustration, notes, user_id, session_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    feedback.task_id,
                    feedback.ease_of_use,
                    feedback.trust,
                    feedback.productivity_gain,
                    feedback.mental_demand,
                    feedback.effort,
                    feedback.frustration,
                    feedback.notes,
                    feedback.user_id,
                    feedback.session_id,
                ),
            )
            connection.commit()
        return feedback

    def list_feedback(self) -> list[EvaluationFeedback]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT task_id, ease_of_use, trust, productivity_gain,
                       mental_demand, effort, frustration, notes, user_id, session_id
                FROM evaluation_feedback
                ORDER BY id ASC
                """
            ).fetchall()
        return [
            EvaluationFeedback(
                task_id=row[0],
                ease_of_use=int(row[1]),
                trust=int(row[2]),
                productivity_gain=int(row[3]),
                mental_demand=int(row[4]),
                effort=int(row[5]),
                frustration=int(row[6]),
                notes=row[7],
                user_id=row[8] or "",
                session_id=row[9] or "",
            )
            for row in rows
        ]

    def summarize_feedback(self) -> dict[str, Any]:
        feedback = self.list_feedback()
        if not feedback:
            return {
                "count": 0,
                "averages": {
                    "ease_of_use": 0.0,
                    "trust": 0.0,
                    "productivity_gain": 0.0,
                    "mental_demand": 0.0,
                    "effort": 0.0,
                    "frustration": 0.0,
                },
            }

        def average(values: list[int]) -> float:
            return round(sum(values) / len(values), 2)

        return {
            "count": len(feedback),
            "averages": {
                "ease_of_use": average([item.ease_of_use for item in feedback]),
                "trust": average([item.trust for item in feedback]),
                "productivity_gain": average([item.productivity_gain for item in feedback]),
                "mental_demand": average([item.mental_demand for item in feedback]),
                "effort": average([item.effort for item in feedback]),
                "frustration": average([item.frustration for item in feedback]),
            },
        }

    def add_nasa_tlx(self, rating: NasaTlxRating, *, require_session: bool = False) -> NasaTlxRating:
        with closing(self._connect()) as connection:
            if require_session:
                self._check_session(connection, rating.user_id, rating.session_id)
            connection.execute(
                """
                INSERT INTO nasa_tlx_ratings (
                    task_id, user_id, session_id, timestamp, mental_demand, physical_demand, context_switching, temporal_demand,
                    performance, effort, frustration, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rating.task_id,
                    rating.user_id,
                    rating.session_id,
                    rating.timestamp,
                    rating.mental_demand,
                    rating.physical_demand,
                    rating.context_switching,
                    rating.temporal_demand,
                    rating.performance,
                    rating.effort,
                    rating.frustration,
                    rating.notes,
                ),
            )
            connection.commit()
        return rating

    def list_nasa_tlx(self) -> list[NasaTlxRating]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT task_id, mental_demand, physical_demand, temporal_demand,
                       performance, effort, frustration, notes, user_id, session_id, timestamp, context_switching
                FROM nasa_tlx_ratings
                ORDER BY id ASC
                """
            ).fetchall()
        return [
            NasaTlxRating(
                task_id=row[0],
                mental_demand=int(row[1]),
                physical_demand=int(row[2]),
                temporal_demand=int(row[3]),
                performance=int(row[4]),
                effort=int(row[5]),
                frustration=int(row[6]),
                notes=row[7],
                user_id=row[8] if len(row) > 8 else "",
                session_id=row[9] if len(row) > 9 else "",
                timestamp=row[10] if len(row) > 10 else "",
                context_switching=int(row[11]) if len(row) > 11 and row[11] is not None else 0,
            )
            for row in rows
        ]

    def summarize_nasa_tlx(self) -> dict[str, Any]:
        rows = self.list_nasa_tlx()
        if not rows:
            return {
                "count": 0,
                "averages": {
                    "mental_demand": 0.0,
                    "physical_demand": 0.0,
                    "temporal_demand": 0.0,
                    "performance": 0.0,
                    "effort": 0.0,
                    "frustration": 0.0,
                    "mean_of_six": 0.0,
                },
            }

        def average(getter: Callable[[NasaTlxRating], int]) -> float:
            values = [getter(item) for item in rows]
            return round(sum(values) / len(values), 2)

        av = {
            "mental_demand": average(lambda r: r.mental_demand),
            "physical_demand": average(lambda r: r.physical_demand),
            "temporal_demand": average(lambda r: r.temporal_demand),
            "performance": average(lambda r: r.performance),
            "effort": average(lambda r: r.effort),
            "frustration": average(lambda r: r.frustration),
        }
        av["mean_of_six"] = round(sum(av.values()) / 6, 2)
        return {"count": len(rows), "averages": av}


# Module-level singleton.
_evaluation_store: EvaluationStore | None = None


def get_evaluation_store() -> EvaluationStore:
    global _evaluation_store
    if _evaluation_store is None:
        _evaluation_store = EvaluationStore()
    return _evaluation_store
