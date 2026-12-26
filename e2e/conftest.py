"""Browser tests: a real app server per fixture and a real browser.

    python -m playwright install chromium     # once; or set E2E_BROWSER_CHANNEL=msedge / chrome
    python -m pytest e2e

No real model is called. Chat runs on the deterministic rule planner, and the streaming test
uses a scripted stand-in for the model API."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(**settings):
    port = free_port()
    work = Path(tempfile.mkdtemp(prefix="twiggy-e2e-"))
    env = {**os.environ, "TWIGGY_SKIP_DOTENV": "1", "DATABASE_PATH": str(work / "e2e.db"), "PORT": str(port),
           "TWIGGY_NOW": "2026-01-15T13:00:00", "MCP_INTERNAL_URL": f"http://127.0.0.1:{port}/mcp", "ORDER_SIM_SPEED": "20", "WEATHER_ENABLED": "0", "STT_PROVIDER": "none", **settings}
    log = work / "server.log"
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=ROOT, env=env,
                               stdout=log.open("w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            httpx.get(f"{base}/health", timeout=1).raise_for_status()
            break
        except httpx.HTTPError:
            time.sleep(0.2)
    else:
        process.kill()
        raise RuntimeError(log.read_text(errors="replace")[-2000:])
    yield base
    process.terminate()
    process.wait(20)


class SlowModel(BaseHTTPRequestHandler):
    """Stand-in for the model API: one tool call, then a sentence streamed in two halves."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def send(delta):
            self.wfile.write(f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\n".encode())
            self.wfile.flush()

        if body["messages"][-1]["role"] != "tool":
            send({"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "view_cart", "arguments": "{}"}}]})
        else:
            send({"content": "First half of the reply. "})
            time.sleep(3)
            send({"content": "Second half of the reply."})
        self.wfile.write(b"data: [DONE]\n\n")


@pytest.fixture(scope="session")
def server():
    yield from serve(GENIE_PLANNER="rules")


@pytest.fixture(scope="session")
def model_server():
    model = ThreadingHTTPServer(("127.0.0.1", 0), SlowModel)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    yield from serve(GENIE_PLANNER="llm", LLM_PROVIDER="nvidia", LLM_MODEL="scripted/test-double", NVIDIA_API_KEY="test-only",
                     LLM_BASE_URL=f"http://127.0.0.1:{model.server_port}/v1",
                     NVIDIA_BASE_URL=f"http://127.0.0.1:{model.server_port}/v1")
    model.shutdown()


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(channel=os.environ.get("E2E_BROWSER_CHANNEL") or None)
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    tab = context.new_page()
    problems: list[str] = []
    tab.on("pageerror", lambda error: problems.append(str(error)))
    # a refused request (wrong password, unsafe dish) is logged by the browser; script errors and CSP violations are not expected
    tab.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and problems.append(m.text))
    expect.set_options(timeout=20_000)
    yield tab
    context.close()
    assert problems == [], problems
