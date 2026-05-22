"""Telemetry event logger backed by our application SQLite database.

Ported from partner's backend/core/telemetry.py. Adapted to use our shared DB
path from `get_settings()` rather than a separate workspace_assistant.db file.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config.config import get_settings
from backend.models.agent_models import TelemetryEvent


class TelemetryLogger:
    """SQLite-backed event log used by the partner-ported planner/agent flows."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._events: list[TelemetryEvent] = []
        if db_path is None:
            db_path = get_settings().database_path
        self._db_path = Path(db_path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path)

    def _initialize(self) -> None:
        # Parent dir may not exist when called against an explicit test path.
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    details_json TEXT NOT NULL
                )
                """
            )
            connection.commit()

    def log(self, name: str, **details: Any) -> TelemetryEvent:
        event = TelemetryEvent(name=name, timestamp=datetime.now(timezone.utc), details=dict(details))
        self._events.append(event)
        with closing(self._connect()) as connection:
            connection.execute(
                "INSERT INTO telemetry_events (name, timestamp, details_json) VALUES (?, ?, ?)",
                (event.name, event.timestamp.isoformat(), json.dumps(event.details)),
            )
            connection.commit()
        return event

    def list_events(self) -> list[TelemetryEvent]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT name, timestamp, details_json FROM telemetry_events ORDER BY id ASC"
            ).fetchall()
        return [
            TelemetryEvent(
                name=row[0],
                timestamp=datetime.fromisoformat(row[1]),
                details=json.loads(row[2]),
            )
            for row in rows
        ]

    def summarize_by_name(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for event in self.list_events():
            counts[event.name] = counts.get(event.name, 0) + 1
        return counts

    def summarize_tasks(self) -> list[dict[str, Any]]:
        events = self.list_events()
        grouped: dict[str, list[TelemetryEvent]] = {}
        for event in events:
            task_id = str(event.details.get("task_id", "")).strip()
            if not task_id:
                continue
            grouped.setdefault(task_id, []).append(event)

        summaries: list[dict[str, Any]] = []
        for task_id, task_events in grouped.items():
            task_events.sort(key=lambda item: item.timestamp)
            start = task_events[0].timestamp
            end = task_events[-1].timestamp
            decisions: dict[str, int] = {}
            review_action_count = 0
            for event in task_events:
                if event.name == "review_action":
                    review_action_count += 1
                    decision = str(event.details.get("decision", "unknown"))
                    decisions[decision] = decisions.get(decision, 0) + 1
            latest = task_events[-1]
            summaries.append(
                {
                    "task_id": task_id,
                    "event_count": len(task_events),
                    "started_at": start.isoformat(),
                    "last_updated_at": end.isoformat(),
                    "duration_seconds": max((end - start).total_seconds(), 0.0),
                    "latest_action_type": latest.details.get("action_type", ""),
                    "latest_event": latest.name,
                    "review_decisions": decisions,
                    "review_action_count": review_action_count,
                    "correction_count": decisions.get("regenerate", 0),
                }
            )

        summaries.sort(key=lambda item: str(item["started_at"]))
        return summaries


# Module-level singleton — mirrors partner's main.py pattern.
_telemetry: TelemetryLogger | None = None


def get_telemetry() -> TelemetryLogger:
    global _telemetry
    if _telemetry is None:
        _telemetry = TelemetryLogger()
    return _telemetry
