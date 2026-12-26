"""Server-side speech to text, used when the browser cannot recognise speech itself.

Providers (STT_PROVIDER):
  nvidia  NVIDIA NIM chat completions with an audio part, model nemotron-3-nano-omni (verified with this key type)
  openai  any OpenAI-compatible /audio/transcriptions endpoint (STT_BASE_URL, STT_API_KEY, STT_MODEL)
  none    off
  auto    (default) nvidia when NVIDIA_API_KEY is set, otherwise off

Keys stay on the server. The transcript is returned to the page for the user to read and edit;
it is never sent to Genie by itself."""
from __future__ import annotations

import base64
import io
import logging
import wave

import httpx

from ..config import OPENAI_COMPATIBLE, env
from ..errors import TwiggyError

log = logging.getLogger("twiggy.speech")
MAX_BYTES = 2_000_000       # about a minute of 16 kHz mono
MAX_SECONDS = 60
NVIDIA_MODEL = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
HINTS = {
    "en": "The speaker uses Indian English.",
    "hi": "The speaker uses Hindi. Write it in Devanagari.",
    "hinglish": "The speaker mixes Hindi and English. Write it in Latin letters exactly as spoken; do not translate.",
}


def provider() -> str:
    chosen = env("STT_PROVIDER", "auto").lower()
    if chosen == "auto":
        return "nvidia" if env("NVIDIA_API_KEY") else "none"
    if chosen == "nvidia" and not env("NVIDIA_API_KEY"):
        return "none"
    if chosen == "openai" and not (env("STT_API_KEY") and env("STT_BASE_URL")):
        return "none"
    return chosen if chosen in ("nvidia", "openai") else "none"


def model() -> str:
    return env("STT_MODEL", NVIDIA_MODEL if provider() == "nvidia" else "whisper-1")


def status() -> dict:
    name = provider()
    return {"server_transcription": name != "none", "provider": None if name == "none" else name, "model": None if name == "none" else model()}


def check_wav(audio: bytes) -> None:
    if len(audio) > MAX_BYTES:
        raise TwiggyError("AUDIO_TOO_LONG", "That recording is too long. Keep it under a minute.", 413)
    try:
        with wave.open(io.BytesIO(audio)) as clip:
            seconds = clip.getnframes() / clip.getframerate()
            silent = not any(clip.readframes(clip.getnframes()))
    except Exception:  # the wave module raises several kinds of error on crafted headers
        raise TwiggyError("BAD_AUDIO", "Send the recording as a WAV file.", 422)
    if seconds > MAX_SECONDS:
        raise TwiggyError("AUDIO_TOO_LONG", "That recording is too long. Keep it under a minute.", 413)
    if seconds < 0.3 or silent:
        raise TwiggyError("NO_SPEECH", "No speech was heard. Check your microphone and try again.", 422)


def transcribe(audio: bytes, language: str = "en") -> dict:
    name = provider()
    if name == "none":
        raise TwiggyError("STT_UNAVAILABLE", "Server transcription is not configured. Use your browser's voice input, or type.", 503)
    check_wav(audio)
    hint = HINTS.get(language, HINTS["en"])
    try:
        if name == "nvidia":
            url = env("NVIDIA_STT_BASE_URL", OPENAI_COMPATIBLE["nvidia"]).rstrip("/") + "/chat/completions"
            body = {"model": model(), "max_tokens": 512, "temperature": 0, "chat_template_kwargs": {"enable_thinking": False},
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": f"Transcribe the speech exactly as spoken. {hint} Reply with the transcript only. "
                                                 "If there is no speech, reply with an empty message."},
                        {"type": "audio_url", "audio_url": {"url": "data:audio/wav;base64," + base64.b64encode(audio).decode()}}]}]}
            response = httpx.post(url, headers={"Authorization": f"Bearer {env('NVIDIA_API_KEY')}"}, json=body, timeout=45)
            response.raise_for_status()
            text = response.json()["choices"][0]["message"].get("content") or ""
        else:
            url = env("STT_BASE_URL").rstrip("/") + "/audio/transcriptions"
            data = {"model": model(), **({"language": language} if language in ("en", "hi") else {})}
            response = httpx.post(url, headers={"Authorization": f"Bearer {env('STT_API_KEY')}"}, data=data,
                                  files={"file": ("speech.wav", audio, "audio/wav")}, timeout=45)
            response.raise_for_status()
            text = response.json().get("text") or ""
    except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError, AttributeError) as error:
        log.warning("transcription failed: %s", type(error).__name__)
        raise TwiggyError("STT_FAILED", "Transcription failed. Try again, or type your message.", 502)
    text = " ".join(str(text).split())[:1000]
    if not text:
        raise TwiggyError("NO_SPEECH", "No speech was recognised. Try again a little closer to the microphone.", 422)
    return {"transcript": text, "provider": name, "model": model()}
