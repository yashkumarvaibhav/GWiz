from __future__ import annotations

import backend.config.env_loader  # noqa: F401 — loads `.env` from project root

import argparse
import json
from dataclasses import asdict, is_dataclass
from typing import Any

from backend.core.agent_controller import AgentController
from backend.core.memory import SharedMemoryStore
from backend.core.telemetry import TelemetryLogger


def _serialize(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _serialize(val) for key, val in asdict(value).items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize(val) for key, val in value.items()}
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Human-AI Workspace Assistant CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    inbox_parser = subparsers.add_parser("inbox", help="List inbox items")
    inbox_parser.set_defaults(handler=handle_inbox)

    respond_parser = subparsers.add_parser("respond", help="Generate a plan from email text")
    respond_parser.add_argument("text", help="Email text to analyze")
    respond_parser.set_defaults(handler=handle_respond)

    execute_parser = subparsers.add_parser("execute", help="Execute a reviewed action")
    execute_parser.add_argument("action_type", help="Action type such as review_meeting_suggestions")
    execute_parser.add_argument("--title", default="", help="Event or reminder title")
    execute_parser.add_argument("--start", default="", help="Meeting start time")
    execute_parser.add_argument("--end", default="", help="Meeting end time")
    execute_parser.add_argument("--reminder-at", dest="reminder_at", default="", help="Reminder time")
    execute_parser.set_defaults(handler=handle_execute)
    return parser


def _controller() -> AgentController:
    return AgentController(telemetry=TelemetryLogger(), memory=SharedMemoryStore())


def handle_inbox(_: argparse.Namespace) -> dict[str, object]:
    return {"emails": _controller().list_inbox()}


def handle_respond(args: argparse.Namespace) -> dict[str, object]:
    return _controller().respond_to_email(args.text)


def handle_execute(args: argparse.Namespace) -> dict[str, object]:
    result = _controller().execute_suggestion(
        args.action_type,
        {
            "title": args.title,
            "start": args.start,
            "end": args.end,
            "reminder_at": args.reminder_at,
        },
    )
    return {"result": result}


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    payload = args.handler(args)
    print(json.dumps(_serialize(payload), indent=2, default=str))


if __name__ == "__main__":
    main()
