"""The server as it is deployed: real `python -m app` processes, a production configuration, and a backup put back elsewhere."""
from __future__ import annotations

import base64
import json
import logging
import os
import secrets
import sqlite3
import subprocess
import sys
import time
import uuid
from contextlib import closing
from pathlib import Path

import httpx
import jwt
import pytest

from app import backup, db, logs, preflight
from app.config import settings
from conftest import free_port

ROOT = Path(__file__).resolve().parent.parent
GOOD = {"TWIGGY_ENV": "production", "JWT_SECRET": secrets.token_urlsafe(48), "MCP_ALLOWED_HOSTS": "twiggy.example.com"}


class Server:
    def __init__(self, folder: Path, log: Path, **env):
        self.port, self.log = free_port(), log
        self.base = f"http://127.0.0.1:{self.port}"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("TWIGGY", "LLM", "NVIDIA", "RENDER", "MCP_", "EVAL", "GENIE", "JWT"))}
        self.env |= {"TWIGGY_SKIP_DOTENV": "1", "DATABASE_PATH": str(folder / "twiggy.db"), "PORT": str(self.port), "GENIE_PLANNER": "rules",
                     "WEATHER_ENABLED": "0", "STT_PROVIDER": "none", **env}
        self.process = None

    def start(self):
        with open(self.log, "ab") as out:
            self.process = subprocess.Popen([sys.executable, "-m", "app"], cwd=ROOT, env=self.env, stdout=out, stderr=subprocess.STDOUT)
        for _ in range(300):
            assert self.process.poll() is None, self.log.read_text(encoding="utf-8")
            try:
                if httpx.get(self.base + "/ready", timeout=2).status_code == 200:
                    return self
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise AssertionError("not ready: " + self.log.read_text(encoding="utf-8"))

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()  # on Windows this is a kill, so a restart also proves recovery from one
            self.process.wait(20)

    def run(self, *args):
        return subprocess.run([sys.executable, *args], cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=120)


@pytest.fixture
def servers():
    made = []
    yield lambda *a, **k: made.append(Server(*a, **k)) or made[-1]
    for server in made:
        server.stop()


def _rows(path: Path) -> dict:
    with closing(sqlite3.connect(path)) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {t: sorted(map(repr, conn.execute(f"SELECT * FROM {t}"))) for t in tables}


def test_backup_and_restore_into_a_fresh_place(servers, tmp_path):
    """Data made over the network, copied from the running server, put into an empty folder, and served from there."""
    old, new = tmp_path / "old", tmp_path / "new"
    same = {"TWIGGY_NOW": "2026-01-15T13:00:00", "JWT_SECRET": secrets.token_urlsafe(48), "ORDER_SIM_SPEED": "0.01"}
    first = servers(old, tmp_path / "old.log", **same).start()
    state = tmp_path / "state.json"
    checked = first.run("scripts/verify_deployment.py", first.base, "--save", str(state))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    headers, convo = {"Authorization": f"Bearer {json.loads(state.read_text())['token']}"}, uuid.uuid4().hex
    chat = {"message": "preview my order", "conversation_id": convo}
    assert httpx.post(first.base + "/api/genie/chat", json=chat, headers=headers, timeout=60).status_code == 200
    copy = tmp_path / "copies" / "one.db"
    made = first.run("-m", "app.backup", "create", str(copy))  # while it serves
    assert made.returncode == 0, made.stderr
    first.stop()

    second = servers(new, tmp_path / "new.log", **same)
    put_back = second.run("-m", "app.backup", "restore", str(copy))
    assert put_back.returncode == 0, put_back.stderr
    before, after = _rows(copy), _rows(new / "twiggy.db")
    assert before == after
    assert all(before[t] for t in ("users", "cart_items", "confirmations", "orders", "conversations", "idempotency_records"))
    assert sorted(json.dumps(db.migration_names())) == sorted(json.dumps([eval(r)[0] for r in after["schema_migrations"]]))
    second.start()
    checked = second.run("scripts/verify_deployment.py", second.base, "--check", str(state))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    again = httpx.post(second.base + "/api/genie/chat", json={**chat, "message": "show my cart"}, headers=headers, timeout=60)
    assert again.status_code == 200 and '"done"' in again.text


def test_production_starts_closed(servers, tmp_path):
    server = servers(tmp_path / "db", tmp_path / "log", **GOOD).start()
    for path, body in (("/api/eval/token", {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500}), ("/docs", None), ("/openapi.json", None)):
        answer = httpx.post(server.base + path, json=body) if body else httpx.get(server.base + path)
        assert answer.status_code == 404, path
    assert "max-age" in httpx.get(server.base + "/").headers["strict-transport-security"]
    person = {"email": f"{uuid.uuid4().hex}@example.invalid", "password": uuid.uuid4().hex, "name": "A", "city": "Pune"}
    token = httpx.post(server.base + "/api/auth/register", json=person, timeout=30).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    unkeyed = httpx.post(server.base + "/api/cart/items", json={"dish_id": "D0001"}, headers=headers)
    assert unkeyed.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"
    evil = {**headers, "Host": "evil.example.net", "Accept": "application/json, text/event-stream"}
    assert httpx.post(server.base + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=evil).status_code == 421
    # a second server on the same database gives up, and the first goes on
    env = {**server.env, "PORT": str(free_port())}
    second = subprocess.run([sys.executable, "-m", "app"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert second.returncode != 0 and "Another Twiggy server" in second.stdout + second.stderr
    assert httpx.get(server.base + "/ready").json()["status"] == "ready"
    lines = [line for line in server.log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert all(json.loads(line)["level"] for line in lines) and token not in "".join(lines) and person["email"] not in "".join(lines)


def test_production_without_its_secrets_does_not_start(servers, tmp_path):
    server = servers(tmp_path / "db", tmp_path / "log", TWIGGY_ENV="production")
    result = server.run("-m", "app")
    assert result.returncode == 78 and "JWT_SECRET" in result.stderr and "MCP_ALLOWED_HOSTS" in result.stderr
    assert not (tmp_path / "db" / ".jwt_secret").exists()
    assert server.run("-m", "app.preflight").returncode == 1


@pytest.fixture
def hosted(monkeypatch, tmp_path):
    monkeypatch.delenv("RENDER", raising=False)
    for name, value in {**GOOD, "DATABASE_PATH": str(tmp_path / "x.db")}.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


@pytest.mark.parametrize("name,value,says", [
    ("JWT_SECRET", "", "JWT_SECRET is not set"), ("JWT_SECRET", "short", "JWT_SECRET is too short"), ("JWT_SECRET", "a" * 64, "JWT_SECRET"),
    ("JWT_SECRET", "please-change-me-0123456789-abcdefgh", "placeholder"), ("MCP_ALLOWED_HOSTS", "", "MCP_ALLOWED_HOSTS"),
    ("TWIGGY_SECRETS_KEY", "not-a-key", "TWIGGY_SECRETS_KEY"), ("TWIGGY_SECRETS_KEY", base64.b64encode(b"short").decode(), "TWIGGY_SECRETS_KEY"),
    ("TWIGGY_LOCAL_CLAUDE", "1", "TWIGGY_LOCAL_CLAUDE"), ("WEB_CONCURRENCY", "4", "WEB_CONCURRENCY"), ("LLM_EXTRA_BODY", "{oops", "llm_extra_body"),
    ("HIGH_VALUE_THRESHOLD", "lots", "high_value_threshold")])
def test_each_unsafe_production_setting_is_named_and_not_shown(hosted, name, value, says):
    assert preflight.problems() == []
    hosted.setenv(name, value)
    found = preflight.problems()
    assert len(found) == 1 and says in found[0] and (len(value) < 6 or value not in found[0])
    hosted.setenv("TWIGGY_ENV", "development")
    assert preflight.problems() == []


def test_what_production_should_know_is_said(hosted):
    quiet = len(preflight.warnings())
    hosted.setenv("EVAL_TOKEN_ENABLED", "1")
    hosted.setenv("REQUIRE_IDEMPOTENCY_KEY", "0")
    assert settings.eval_token_enabled and not settings.require_idempotency_key and len(preflight.warnings()) == quiet + 2


def test_not_ready_until_the_schema_is_current(server, monkeypatch):
    assert httpx.get(server + "/ready").json() == {"status": "ready", "migrations": {"applied": len(db.migration_names()), "waiting": []}}
    names = db.migration_names()
    monkeypatch.setattr(db, "migration_names", lambda: [*names, "999_next.sql"])
    assert httpx.get(server + "/ready").status_code == 503 and httpx.get(server + "/health").status_code == 200
    monkeypatch.undo()
    monkeypatch.setattr(db, "read", lambda: 1 / 0)
    broken = httpx.get(server + "/ready")
    assert broken.status_code == 503 and broken.json() == {"status": "not ready"}


def test_a_backup_never_overwrites_and_a_damaged_one_is_refused(server, tmp_path, monkeypatch):
    copy = tmp_path / "copy.db"
    backup.create(copy)
    with pytest.raises(ValueError, match="never overwritten"):
        backup.create(copy)
    with pytest.raises(ValueError, match="away first"):  # the live database is in the way
        backup.restore(copy)
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "empty" / "twiggy.db"))
    raw = bytearray(copy.read_bytes())
    raw[len(raw) // 2] ^= 255
    copy.write_bytes(raw)
    with pytest.raises(ValueError, match="checksum"):
        backup.restore(copy)
    (tmp_path / "copy.db.sha256").unlink()
    copy.write_bytes(b"not a database, whatever its name is" * 100)
    with pytest.raises(ValueError, match="cannot be read"):
        backup.restore(copy)
    assert not (tmp_path / "empty" / "twiggy.db").exists()


def test_a_backup_from_newer_code_is_refused(server, tmp_path):
    copy = tmp_path / "copy.db"
    backup.create(copy)
    (tmp_path / "copy.db.sha256").unlink()
    with closing(sqlite3.connect(copy)) as conn:
        conn.execute("INSERT INTO schema_migrations VALUES ('999_next.sql')")
        conn.commit()
    with pytest.raises(ValueError, match="newer version"):
        backup.check(copy)


@pytest.mark.parametrize("secret", ["Bearer abc.def.ghi", "sk-ant-0123456789abc", "nvapi-0123456789", "cnf_0123456789abcdef", "someone@example.com",
                                    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1In0.sig", "https://h/x?token=plain-value"])
@pytest.mark.parametrize("form", [logs.Json(), logs.Text("%(message)s")], ids=["json", "text"])
def test_logs_leave_credentials_out(form, secret):
    try:
        raise ValueError(f"call failed: {secret}")
    except ValueError:
        record = logging.LogRecord("x", logging.ERROR, "f", 1, "sent %s now", (secret,), sys.exc_info())
    line = form.format(record)
    assert secret not in line and "plain-value" not in line and "now" in line


KEY = "test-secret-that-is-long-enough-for-hs256-signing"


@pytest.mark.parametrize("change,key,algorithm", [
    ({"exp": -5}, KEY, "HS256"), ({"aud": "other"}, KEY, "HS256"), ({"iss": "other"}, KEY, "HS256"), ({"nbf": 600}, KEY, "HS256"),
    ({"exp": None}, KEY, "HS256"), ({"aud": None}, KEY, "HS256"), ({"iss": None}, KEY, "HS256"), ({"iat": None}, KEY, "HS256"), ({"sub": None}, KEY, "HS256"),
    ({"sub": "u_nobody"}, KEY, "HS256"), ({}, "another-secret-that-is-long-enough-to-sign", "HS256"), ({}, KEY, "HS512"), ({}, None, "none")])
def test_one_wrong_thing_in_a_token_is_enough(server, make_user, change, key, algorithm):
    now = int(time.time())  # not when the file is loaded: a long run would outlive the good token
    change = {k: now + v if k in ("exp", "nbf") and v is not None else v for k, v in change.items()}
    claims = {"aud": "twiggy", "iss": "twiggy", "iat": now, "exp": now + 600, "sub": make_user().get("/api/me")["id"]}
    ask = lambda token: [httpx.get(server + "/api/me", headers={"Authorization": f"Bearer {token}"}).status_code,  # noqa: E731
                         httpx.post(server + "/mcp", headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"},
                                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code]
    assert ask(jwt.encode(claims, KEY, algorithm="HS256")) == [200, 200]  # the control: nothing else is wrong with it
    bad = {k: v for k, v in {**claims, **change}.items() if v is not None}
    assert ask(jwt.encode(bad, key, algorithm=algorithm)) == [401, 401]


def test_the_demo_login_is_made_once_and_works(server, monkeypatch):
    from app import seed

    email = f"demo-{uuid.uuid4().hex[:8]}@twiggy.example"
    ask = lambda: httpx.post(server + "/api/auth/login", json={"email": email, "password": "a-demo-password"}).status_code  # noqa: E731
    monkeypatch.setenv("DEMO_LOGIN", "")
    seed.demo_account()
    assert ask() == 401
    monkeypatch.setenv("DEMO_LOGIN", f"{email}:a-demo-password")
    seed.demo_account()
    seed.demo_account()  # the next start finds it there
    assert ask() == 200
