"""Transport helpers for OpenAI Responses API.

Ported verbatim from partner's backend/openai/openai_responses.py.
No internal-backend imports — pure standard-library helpers, so no fixes needed.
"""

from __future__ import annotations

import json
from typing import Any
from collections.abc import Callable
from urllib import request

ResponseTransport = Callable[[dict[str, Any], str], dict[str, Any]]


def default_openai_transport(payload: dict[str, Any], api_key: str) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        url="https://api.openai.com/v1/responses",
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    with request.urlopen(req, timeout=30) as response:  # noqa: S310  Fixed HTTPS OpenAI Responses endpoint.
        return json.loads(response.read().decode("utf-8"))


def extract_structured_json(response_json: dict[str, Any]) -> dict[str, Any]:
    if isinstance(response_json.get("output_parsed"), dict):
        return response_json["output_parsed"]

    if isinstance(response_json.get("output_text"), str) and response_json["output_text"].strip():
        return json.loads(response_json["output_text"])

    for item in response_json.get("output", []):
        if isinstance(item, dict) and item.get("type") == "message":
            for content in item.get("content", []):
                if not isinstance(content, dict):
                    continue
                if isinstance(content.get("parsed"), dict):
                    return content["parsed"]
                text_value = content.get("text")
                if isinstance(text_value, str) and text_value.strip():
                    return json.loads(text_value)

    raise ValueError("Could not extract structured JSON from Responses API payload.")


def post_json_schema_response(
    *,
    api_key: str,
    model: str,
    system_prompt: str,
    user_content: str,
    schema_block: dict[str, Any],
    transport: ResponseTransport | None = None,
) -> dict[str, Any]:
    payload = {
        "model": model,
        "input": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": schema_block["name"],
                "strict": True,
                "schema": schema_block["schema"],
            }
        },
    }
    send = transport or default_openai_transport
    response_json = send(payload, api_key)
    return extract_structured_json(response_json)
