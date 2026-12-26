"""Every test session runs a real uvicorn server on a free port with a throwaway database."""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["TWIGGY_SKIP_DOTENV"] = "1"



def reply_text(events) -> str:
    """What the person is left looking at: the streamed pieces, or what replaced them."""
    text = ""
    for e in events:
        text = text + e["delta"] if e["type"] == "text" else e["text"] if e["type"] == "replace" else text
    return text

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    port = free_port()
    os.environ.update({
        "DATABASE_PATH": str(tmp_path_factory.mktemp("db") / "test.db"), "PORT": str(port), "LLM_API_KEY": "", "GENIE_PLANNER": "rules",
        "JWT_SECRET": "test-secret-that-is-long-enough-for-hs256-signing", "TWIGGY_NOW": "2026-01-15T13:00:00",
        "ORDER_SIM_SPEED": "1", "EVAL_TOKENS_PER_MINUTE": "10000",
        "LLM_TURNS_PER_HOUR": "100000", "LLM_TURNS_PER_ADDRESS_PER_HOUR": "100000",  # one run makes many model turns
        "CHAT_PER_USER_PER_MINUTE": "1000", "REGISTRATIONS_PER_HOUR": "1000", "WEATHER_ENABLED": "0", "STT_PROVIDER": "none", "GROUP_JOINS_PER_MINUTE": "1000",
        "MCP_INTERNAL_URL": f"http://127.0.0.1:{port}/mcp",
    })
    import uvicorn

    from app.main import create_app

    instance = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    for _ in range(300):
        if instance.started:
            break
        time.sleep(0.1)
    assert instance.started
    yield f"http://127.0.0.1:{port}"
    instance.should_exit = True
    thread.join(timeout=10)


class Client:
    def __init__(self, base: str, token: str):
        self.base, self.token = base, token
        self.http = httpx.Client(base_url=base, headers={"Authorization": f"Bearer {token}"}, timeout=60)

    def chat(self, message: str, conversation: str) -> dict:
        response = self.http.post("/api/genie/chat", json={"message": message, "conversation_id": conversation})
        response.raise_for_status()
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        out = {"events": events, "text": reply_text(events),
               "tools": [e["name"] for e in events if e["type"] == "tool_call"], "done": events[-1]}
        for kind, key in (("preview", "preview"), ("order", "order"), ("error", "message")):
            found = [e[key] for e in events if e["type"] == kind]
            out[kind] = found[-1] if found else None
        return out

    def get(self, path: str):
        return self.http.get(path).json()


@pytest.fixture
def make_user(server):
    def make(diet="veg", allergens=(), budget=500, city="Bengaluru") -> Client:
        response = httpx.post(f"{server}/api/eval/token", json={"diet": diet, "allergens": list(allergens), "city": city, "budget": budget})
        response.raise_for_status()
        return Client(server, response.json()["token"])

    return make
