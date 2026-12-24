"""Speech-to-text fallback for browsers without their own recognition."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request

from .api import current_user
from .limits import client_ip, limit_attempts
from .services import speech

router = APIRouter(prefix="/api/voice")


@router.get("/status")
def status():
    return speech.status()


@router.post("/transcribe")
async def transcribe(request: Request, language: str = "en", user: dict = Depends(current_user)):
    limit_attempts(f"stt-user:{user['id']}", 10)
    audio = await request.body()
    if speech.provider() != "none":
        speech.check_wav(audio)  # junk is refused before it can use up anyone's share
        limit_attempts(f"stt-address:{client_ip(request)}", 60, window=3600)
        limit_attempts("stt-all", 300, window=3600)  # accounts are free; provider calls are not
    return await asyncio.to_thread(speech.transcribe, audio, language)
