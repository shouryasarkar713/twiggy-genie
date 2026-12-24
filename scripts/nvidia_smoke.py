"""Live check of the production model integration through the running application (not a direct HTTP call).

    python scripts/nvidia_smoke.py [out.json]

Uses the configured NVIDIA key from the environment or .env, which is never printed. Makes a few real model calls."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FAKE_KEY = "nvapi-SYNTHETIC-CANARY-0000000000000000000000000000"


def serve(extra: dict) -> tuple[subprocess.Popen, str, Path]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    work = Path(tempfile.mkdtemp(prefix="twiggy-smoke-"))
    env = {**os.environ, "DATABASE_PATH": str(work / "db.sqlite"), "PORT": str(port), "MCP_INTERNAL_URL": f"http://127.0.0.1:{port}/mcp",
           "TWIGGY_NOW": "2026-01-15T13:00:00", "TWIGGY_ENV": "evaluation", "GENIE_PLANNER": "llm", "WEATHER_ENABLED": "0", **extra}
    log = work / "server.log"
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=ROOT, env=env,
                               stdout=log.open("w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            httpx.get(f"{base}/health", timeout=1).raise_for_status()
            return process, base, log
        except httpx.HTTPError:
            time.sleep(0.2)
    process.kill()
    raise SystemExit("server did not start")


def user(base: str) -> httpx.Client:
    body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1500}
    token = httpx.post(f"{base}/api/eval/token", json=body, timeout=30).raise_for_status().json()["token"]
    return httpx.Client(base_url=base, headers={"Authorization": f"Bearer {token}"}, timeout=300)


def say(client: httpx.Client, chat: str, message: str) -> dict:
    started = time.perf_counter()
    events, stamps = [], []
    with client.stream("POST", "/api/genie/chat", json={"message": message, "conversation_id": chat}) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
                stamps.append(time.perf_counter() - started)
    done = events[-1]
    text = ""
    for e in events:
        text = text + e["delta"] if e["type"] == "text" else e["text"] if e["type"] == "replace" else text
    return {"message": message, "planner": done.get("planner"), "model": done.get("model"), "usage": done.get("usage"),
            "tool_calls": [e["name"] for e in events if e["type"] == "tool_call"],
            "tool_results_ok": [e["ok"] for e in events if e["type"] == "tool_result"],
            "text_events": sum(e["type"] == "text" for e in events),
            "first_text_s": next((round(t, 1) for e, t in zip(events, stamps) if e["type"] == "text"), None),
            "total_s": round(time.perf_counter() - started, 1), "awaiting_confirmation": done.get("awaiting_confirmation"),
            "errors": [e["message"] for e in events if e["type"] == "error"], "reply": text[:600], "raw": json.dumps(events)}


def main() -> None:
    from app.config import settings

    assert settings.llm_provider == "nvidia" and settings.llm_api_key, "NVIDIA is not the configured provider, or no key"
    report = {"provider": settings.llm_provider, "model": settings.llm_model, "base_url": settings.llm_base_url, "turns": [], "checks": {}}
    checks = report["checks"]

    listed = httpx.get(f"{settings.llm_base_url}/models", headers={"Authorization": f"Bearer {settings.llm_api_key}"}, timeout=60)
    checks["model_listed_by_endpoint"] = listed.status_code == 200 and any(m.get("id") == settings.llm_model for m in listed.json().get("data", []))

    process, base, log = serve({})
    try:
        client, chat = user(base), uuid.uuid4().hex
        for message in ("Hello! In one sentence, what can you help me with?",
                        "Add one masala dosa to my cart",
                        "Make it two",
                        "What is in my cart and what is the total?",
                        "Show my order", "yes"):
            report["turns"].append(say(client, chat, message))
        orders = client.get("/api/orders").json()["orders"]
        checks["order_placed_after_explicit_yes"] = len(orders) == 1
        checks["order_quantity_two"] = bool(orders) and sum(i["quantity"] for i in orders[0]["items"]) == 2
    finally:
        process.terminate()
        process.wait(30)
    turns = report["turns"]
    key = settings.llm_api_key
    checks["all_model_turns_used_the_model"] = all(t["planner"] in ("llm", "code") for t in turns) and any(t["planner"] == "llm" for t in turns)
    checks["native_tool_calls_and_results"] = any(t["tool_calls"] and any(t["tool_results_ok"]) for t in turns)
    checks["streamed_in_pieces"] = any(t["planner"] == "llm" and t["text_events"] > 1 for t in turns)
    checks["token_usage_reported"] = any((t["usage"] or {}).get("prompt_tokens") for t in turns)
    checks["no_errors"] = not any(t["errors"] for t in turns)
    checks["key_absent_from_server_log_and_events"] = key not in log.read_text(encoding="utf-8", errors="replace") and not any(key in t["raw"] for t in turns)

    # failure paths against the real endpoint, with a synthetic key and a model that does not exist
    for name, extra in (("wrong_key", {"NVIDIA_API_KEY": FAKE_KEY}), ("unknown_model", {"LLM_MODEL": "nvidia/no-such-model"})):
        process, base, log = serve(extra)
        try:
            client = user(base)
            turn = say(client, uuid.uuid4().hex, "Add one masala dosa to my cart")
            report["turns"].append({**turn, "scenario": name})
            checks[f"{name}_reported_as_unavailable"] = turn["planner"] in ("llm-error", "unavailable")
            checks[f"{name}_changed_nothing"] = not client.get("/api/cart").json()["items"] and not client.get("/api/orders").json()["orders"]
            checks[f"{name}_key_not_echoed"] = FAKE_KEY not in turn["raw"] and FAKE_KEY not in log.read_text(encoding="utf-8", errors="replace") \
                and key not in turn["raw"]
        finally:
            process.terminate()
            process.wait(30)

    for turn in report["turns"]:
        turn.pop("raw")
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "evals" / "results" / "nvidia" / "smoke.json"
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(checks, indent=1))
    for t in report["turns"]:
        print(f"- [{t.get('scenario', 'normal')}] {t['message']!r}: planner={t['planner']} tools={t['tool_calls']} "
              f"first_text={t['first_text_s']}s total={t['total_s']}s usage={t['usage']}")
    sys.exit(0 if all(checks.values()) else 1)


if __name__ == "__main__":
    main()
