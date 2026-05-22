"""/agent — ported partner endpoints driven by the AgentController.

For now only /agent/transcribe is wired (phase 5d). Phase 5g will add
/agent/respond, /agent/execute, /agent/review, /agent/langchain.
"""

from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, UploadFile

from backend.services.whisper import transcribe_audio


router = APIRouter(prefix="/agent", tags=["agent"])


@router.post("/transcribe")
async def transcribe_audio_endpoint(file: UploadFile = File(...)) -> dict[str, str]:
    try:
        text = await transcribe_audio(file)
        return {"text": text}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
