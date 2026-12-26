"""Choosing and connecting a model: ownership, encryption, the local-only guard and no silent fallback.

The Claude CLI is the stand-in program; no subscription or key is used."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import pytest

from app import db
from app.config import settings
from app.genie import claude_cli
from app.genie.model_config import ModelConfig, server_default
from app.local_only import is_local
from app.services import ai_connections

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]
KEY = "nvapi-canary-0123456789"


@pytest.fixture
def claude(monkeypatch, server):
    monkeypatch.setenv("TWIGGY_LOCAL_CLAUDE", "1")
    monkeypatch.setenv("TWIGGY_CLAUDE_COMMAND", json.dumps(FAKE))
    monkeypatch.setenv("GENIE_PLANNER", "llm")
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")  # the server's own setting, which a user's choice must override
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-server-canary")
    with db.write() as conn:
        conn.execute("DELETE FROM ai_connections")


def connect(client, provider="claude_cli", **body):
    return client.http.put(f"/api/ai/connections/{provider}", json=body)


def use(client, provider):
    return client.http.put("/api/ai/active", json={"provider": provider})


def test_the_users_claude_choice_answers_and_the_servers_provider_does_not(make_user, claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE", "text")
    client = make_user()
    assert connect(client).status_code == 200 and use(client, "claude_cli").status_code == 200
    status = client.get("/api/genie/status")
    assert (status["provider"], status["model"], status["source"]) == ("claude_cli", "claude-haiku-5-5", "user")
    done = client.chat("what can you do?", uuid.uuid4().hex)["done"]
    assert (done["provider"], done["model"]) == ("claude_cli", "claude-haiku-5-5")


@pytest.mark.parametrize("scenario", ["auth", "usage_limit", "malformed", "init_model"])
def test_a_failing_claude_says_so_keeps_the_cart_and_never_falls_back(make_user, claude, monkeypatch, scenario):
    monkeypatch.setenv("FAKE_CLAUDE", scenario)
    client = make_user()
    connect(client), use(client, "claude_cli")
    dish = client.get("/api/restaurants?dish_query=masala%20dosa")["restaurants"][0]["matching_dishes"][0]
    client.http.post("/api/cart/items", json={"dish_id": dish["id"]})
    turn = client.chat("something nice please", uuid.uuid4().hex)
    assert turn["done"]["planner"] in ("llm-error", "unavailable") and not turn["order"]
    assert "unavailable" in turn["text"].lower() and "nvidia" not in turn["text"].lower()
    assert len(client.get("/api/cart")["items"]) == 1


def test_one_persons_subscription_serves_one_account(make_user, claude):
    first, second = make_user(), make_user()
    assert connect(first).status_code == 200
    refused = connect(second)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "CLAUDE_CLI_TAKEN"
    assert use(second, "claude_cli").status_code == 404


@pytest.mark.parametrize("headers", [{"Host": "twiggy.example.com"}, {"Origin": "https://evil.example"}, {"Host": "["},
                                     {"X-Forwarded-For": "203.0.113.9"}, {"Via": "1.1 proxy"}, {"X-Forwarded-Host": "a.example"},
                                     {"CF-Connecting-IP": "203.0.113.9"}])
def test_only_this_computer_reaches_the_claude_runtime(make_user, claude, monkeypatch, headers):
    client = make_user()
    for method, path, body in (("put", "/api/ai/connections/claude_cli", {}), ("get", "/api/ai/claude", None)):
        response = client.http.request(method.upper(), path, json=body, headers=headers)
        assert response.status_code == 403, (path, response.text)
    connect(client), use(client, "claude_cli")
    turn = client.http.post("/api/genie/chat", json={"message": "hello there", "conversation_id": uuid.uuid4().hex}, headers=headers)
    assert "only the computer it runs on" in turn.text


@pytest.mark.parametrize("name, value", [("RENDER", "true"), ("TWIGGY_ENV", "production"), ("TWIGGY_LOCAL_CLAUDE", "0")])
def test_the_runtime_is_off_when_hosted_or_not_turned_on(monkeypatch, name, value):
    monkeypatch.setenv("TWIGGY_LOCAL_CLAUDE", "1")
    monkeypatch.setenv(name, value)
    assert ModelConfig("claude_cli", "claude-haiku-5-5").problem()


def test_haiku_is_the_default_once_the_local_runtime_is_on(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("TWIGGY_LOCAL_CLAUDE", "1")
    assert (server_default().provider, server_default().model) == ("claude_cli", "claude-haiku-5-5")


def test_a_key_is_stored_sealed_masked_and_never_returned(make_user, server):
    with db.write() as conn:
        conn.execute("DELETE FROM ai_connections")
    client = make_user()
    saved = connect(client, "nvidia", api_key=KEY)
    assert saved.status_code == 200 and KEY not in saved.text
    listed = client.get("/api/ai")["connections"][0]
    assert listed["hint"] == KEY[-4:] and KEY not in json.dumps(listed)
    with db.read() as conn:
        blob = conn.execute("SELECT secret FROM ai_connections").fetchone()[0]
    assert KEY.encode() not in blob and KEY.encode() not in settings.db_path.read_bytes()
    config = ai_connections.config_for(client.get("/api/me")["id"], "nvidia")
    assert config.api_key == KEY and config.base_url == "" and KEY not in repr(config)


def test_a_sealed_key_does_not_open_for_another_account(make_user, server):
    with db.write() as conn:
        conn.execute("DELETE FROM ai_connections")
    owner, other = make_user(), make_user()
    connect(owner, "nvidia", api_key=KEY)
    other_id = other.get("/api/me")["id"]
    with db.write() as conn:
        conn.execute("UPDATE ai_connections SET user_id = ?", (other_id,))
    with pytest.raises(Exception) as refused:
        ai_connections.config_for(other_id, "nvidia")
    assert refused.value.code == "KEY_UNREADABLE"


def test_one_user_cannot_use_test_or_delete_anothers_connection(make_user, server):
    owner, other = make_user(), make_user()
    connect(owner, "groq", api_key=KEY, model="m")
    assert not other.get("/api/ai")["connections"]
    assert use(other, "groq").status_code == 404
    assert other.http.post("/api/ai/connections/groq/test").status_code == 404
    assert other.http.delete("/api/ai/connections/groq").status_code == 404
    assert owner.get("/api/ai")["connections"][0]["provider"] == "groq"


def test_rotating_a_key_and_disconnecting(make_user, server):
    client = make_user()
    connect(client, "openai", api_key=KEY, model="m1")
    connect(client, "openai", api_key="sk-rotated-9876543210", model="m2")
    listed = client.get("/api/ai")["connections"][0]
    assert (listed["hint"], listed["model"]) == ("3210", "m2")
    connect(client, "openai", model="m3")  # no key given: the stored one stays
    assert client.get("/api/ai")["connections"][0]["hint"] == "3210"
    assert client.http.delete("/api/ai/connections/openai").json()["connections"] == []


def test_a_hosted_server_without_a_secrets_key_stores_nothing(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("TWIGGY_SECRETS_KEY", raising=False)
    with pytest.raises(Exception) as refused:
        ai_connections.seal("u", "openai", KEY)
    assert refused.value.code == "KEY_STORAGE_OFF"
    monkeypatch.setenv("TWIGGY_SECRETS_KEY", base64.b64encode(os.urandom(32)).decode())
    assert KEY.encode() not in ai_connections.seal("u", "openai", KEY)


def test_the_cli_status_carries_no_account_details(make_user, claude):
    body = make_user().http.get("/api/ai/claude").text
    assert "@" not in body and "token" not in body.lower() and "org" not in body.lower()


def test_concurrent_cli_processes_are_limited(monkeypatch):
    assert claude_cli.CONCURRENCY == 2


def test_the_stdio_bridge_offers_the_applications_tools_and_keeps_its_checks(make_user, server):
    client = make_user()
    requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                             "clientInfo": {"name": "t", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "place_order", "arguments": {"confirmation_id": "cnf_made_up"}}}]
    process = subprocess.Popen([sys.executable, "-m", "app.mcp_stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               env={**os.environ, "TWIGGY_TOKEN": client.token, "TWIGGY_URL": f"{server}/mcp"},
                               cwd=Path(__file__).resolve().parent.parent, text=True, encoding="utf-8")
    try:
        answers = {}
        for request in requests:
            process.stdin.write(json.dumps(request) + "\n")
            process.stdin.flush()
            if "id" in request:
                answer = json.loads(process.stdout.readline())
                answers[answer["id"]] = answer
    finally:
        process.kill()
        process.wait()
    assert {"search_restaurants", "add_to_cart", "preview_order", "place_order"} <= {t["name"] for t in answers[2]["result"]["tools"]}
    assert "cnf_" not in json.dumps(client.get("/api/orders")) and not client.get("/api/orders")["orders"]
    refused = json.dumps(answers[3]["result"])
    assert answers[3]["result"].get("isError") or "false" in refused

def test_other_accounts_cannot_use_the_owners_subscription_through_the_server_setting(make_user, claude, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "claude_cli")
    monkeypatch.setenv("FAKE_CLAUDE", "text")
    owner, other = make_user(), make_user()
    for account in (owner, other):  # before anyone connects, nobody gets it
        assert account.get("/api/genie/status")["planner"] == "unavailable"
    connect(owner)
    assert owner.get("/api/genie/status")["planner"] == "llm"
    turn = other.chat("what can you do?", uuid.uuid4().hex)
    assert turn["done"]["planner"] == "unavailable" and "Connect your Claude subscription" in turn["text"]


def test_a_file_named_in_a_message_is_not_attached():
    assert claude_cli.clean_env({})["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1"
