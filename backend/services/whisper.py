"""OpenAI Whisper audio-transcription service.

Ported from partner's backend/core/whisper_service.py. Triage decision was to
live under services/ since it talks to an external API. Reads OPENAI_API_KEY
lazily at call time so dotenv loading order doesn't matter.
"""

from __future__ import annotations

import os

import httpx
from fastapi import UploadFile


async def transcribe_audio(file: UploadFile) -> str:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY not configured")

    url = "https://api.openai.com/v1/audio/transcriptions"
    headers = {"Authorization": f"Bearer {api_key}"}

    content = await file.read()
    files = {"file": (file.filename, content, file.content_type)}
    data = {"model": "whisper-1"}

    async with httpx.AsyncClient() as client:
        response = await client.post(url, headers=headers, data=data, files=files, timeout=60.0)

    response.raise_for_status()
    result = response.json()
    return result.get("text", "")
