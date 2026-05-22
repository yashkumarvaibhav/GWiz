import os
import httpx
from fastapi import UploadFile

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

async def transcribe_audio(file: UploadFile) -> str:
    if not OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY not configured")

    url = "https://api.openai.com/v1/audio/transcriptions"
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}"
    }
    
    # Read file content
    content = await file.read()
    
    files = {
        "file": (file.filename, content, file.content_type)
    }
    data = {
        "model": "whisper-1"
    }
    
    async with httpx.AsyncClient() as client:
        response = await client.post(url, headers=headers, data=data, files=files, timeout=60.0)
        
    response.raise_for_status()
    result = response.json()
    return result.get("text", "")
