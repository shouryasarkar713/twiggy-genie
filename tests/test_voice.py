"""The transcription fallback against a test double of the provider."""
import io
import json
import struct
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


def wav(seconds=1.0, loud=True, rate=16000):
    out = io.BytesIO()
    with wave.open(out, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(rate)
        clip.writeframes(struct.pack("<h", 1000 if loud else 0) * int(seconds * rate))
    return out.getvalue()


class Provider(BaseHTTPRequestHandler):
    text: str | None = "mujhe ek masala dosa chahiye"
    seen: list = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Provider.seen.append((self.path, self.headers["Authorization"], body))
        self.send_response(500 if Provider.text is None else 200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": Provider.text}}]}).encode())


@pytest.fixture
def provider(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Provider.text, Provider.seen = "mujhe ek masala dosa chahiye", []
    for key, value in {"STT_PROVIDER": "nvidia", "NVIDIA_API_KEY": "nvapi-test-double", "NVIDIA_STT_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
                       "STT_BASE_URL": "http://third-party.invalid/v1"}.items():
        monkeypatch.setenv(key, value)
    yield Provider
    server.shutdown()


def send(client, audio, language="hinglish"):
    return client.http.post(f"/api/voice/transcribe?language={language}", content=audio, headers={"Content-Type": "audio/wav"})


def test_audio_becomes_text_and_nothing_else_happens(make_user, provider):
    client = make_user()
    result = send(client, wav()).json()
    assert result["transcript"] == "mujhe ek masala dosa chahiye" and result["provider"] == "nvidia"
    path, auth, body = provider.seen[0]
    assert path == "/v1/chat/completions" and auth == "Bearer nvapi-test-double"
    assert "do not translate" in body["messages"][0]["content"][0]["text"]
    assert client.get("/api/cart")["items"] == [] and client.get("/api/orders")["orders"] == []


@pytest.mark.parametrize("audio,code", [(b"not audio", "BAD_AUDIO"), (wav(loud=False), "NO_SPEECH"), (wav(0.1), "NO_SPEECH"),
                                        (wav(61, rate=8000), "AUDIO_TOO_LONG")], ids=["not-wav", "silent", "too-short", "too-long"])
def test_bad_audio_is_refused_before_it_leaves(make_user, provider, audio, code):
    assert send(make_user(), audio).json()["error"]["code"] == code and provider.seen == []


def test_provider_failure_and_empty_transcript(make_user, provider):
    provider.text = None
    assert send(make_user(), wav()).json()["error"]["code"] == "STT_FAILED"
    provider.text = "   "
    assert send(make_user(), wav()).json()["error"]["code"] == "NO_SPEECH"


def test_needs_a_signed_in_user_and_a_provider(make_user, server, monkeypatch):
    import httpx
    assert httpx.post(f"{server}/api/voice/transcribe", content=wav()).status_code == 401
    monkeypatch.setenv("STT_PROVIDER", "none")
    assert send(make_user(), wav()).json()["error"]["code"] == "STT_UNAVAILABLE"
    assert httpx.get(f"{server}/api/voice/status").json() == {"server_transcription": False, "provider": None, "model": None}


def test_size_limit_is_larger_for_audio_only(make_user):
    client = make_user()
    assert send(client, b"x" * 2_100_000).status_code == 413
    assert client.http.post("/api/cart/items", content=b"x" * 100_000).status_code == 413
