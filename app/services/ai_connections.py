"""A user's own model connections: an API key kept encrypted, or this computer's Claude CLI.

Keys are sealed with AES-GCM and bound to their owner and provider, so a row copied to another account does not
open. The sealing key is outside the database. A stored key is never returned; only its last characters are."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .. import clock, db
from ..config import DEFAULT_MODELS, settings
from ..errors import TwiggyError
from ..genie import claude_cli, llm
from ..genie.model_config import PROVIDERS, ModelConfig, claude_blocked, server_default

_status_cache: tuple[float, dict] | None = None


def _sealing_key() -> bytes:
    if settings.secrets_key:
        try:
            key = base64.b64decode(settings.secrets_key, validate=True)
        except ValueError:
            key = b""
        if len(key) != 32:
            raise TwiggyError("SECRETS_KEY_INVALID", "TWIGGY_SECRETS_KEY must be 32 bytes in base64.", 503)
        return key
    if settings.hosted:  # a key file beside a hosted database would travel with every copy of it
        raise TwiggyError("KEY_STORAGE_OFF", "This server cannot store API keys: TWIGGY_SECRETS_KEY is not set.", 503)
    path = settings.db_path.parent / ".secrets_key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(AESGCM.generate_key(256))
    return path.read_bytes()


def _bound_to(user_id: str, provider: str) -> bytes:
    return f"{user_id}|{provider}".encode()


def seal(user_id: str, provider: str, secret: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(_sealing_key()).encrypt(nonce, secret.encode(), _bound_to(user_id, provider))


def _open(user_id: str, provider: str, blob: bytes) -> str:
    try:
        return AESGCM(_sealing_key()).decrypt(blob[:12], blob[12:], _bound_to(user_id, provider)).decode()
    except InvalidTag as error:
        raise TwiggyError("KEY_UNREADABLE", "The stored key cannot be read. Enter it again.", 409) from error


def listing(user_id: str) -> list[dict]:
    with db.read() as conn:
        rows = conn.execute("SELECT provider, model, hint, active, updated_at FROM ai_connections WHERE user_id = ? ORDER BY provider",
                            (user_id,)).fetchall()
    return [{**dict(row), "active": bool(row["active"])} for row in rows]


def save(user_id: str, provider: str, model: str, api_key: str | None) -> None:
    """Add or change a connection. A new key replaces the old one (rotation); no key keeps it."""
    if provider not in PROVIDERS:
        raise TwiggyError("UNKNOWN_PROVIDER", f"'{provider}' is not a supported provider.")
    model = model.strip() or DEFAULT_MODELS.get(provider, "")
    if not model:
        raise TwiggyError("MODEL_REQUIRED", "Give the model name for this provider.")
    sealed, hint = None, ""
    if provider == "claude_cli":
        if problem := claude_blocked():
            raise TwiggyError("CLAUDE_CLI_OFF", f"Not available: {problem}.", 403)
        if model not in claude_cli.MODELS:
            raise TwiggyError("UNKNOWN_MODEL", f"Choose one of: {', '.join(claude_cli.MODELS)}.")
        if api_key:
            raise TwiggyError("NO_KEY_HERE", "The Claude CLI uses its own login; do not give Twiggy a key or token.")
    elif api_key:
        if not 8 <= len(api_key) <= 512 or not all("!" <= c <= "~" for c in api_key):
            raise TwiggyError("BAD_KEY", "That does not look like an API key (no spaces or line breaks).")
        sealed, hint = seal(user_id, provider, api_key), api_key[-4:]
    with db.write() as conn:
        held = conn.execute("SELECT 1 FROM ai_connections WHERE user_id = ? AND provider = ?", (user_id, provider)).fetchone()
        if provider == "claude_cli" and conn.execute(
                "SELECT 1 FROM ai_connections WHERE provider = 'claude_cli' AND user_id != ?", (user_id,)).fetchone():
            raise TwiggyError("CLAUDE_CLI_TAKEN", "This computer's Claude login is already connected to another account. "
                              "One person's subscription serves one account.", 409)
        if held:
            conn.execute("UPDATE ai_connections SET model = ?, secret = COALESCE(?, secret), hint = CASE WHEN ? = '' THEN hint ELSE ? END, "
                         "updated_at = ? WHERE user_id = ? AND provider = ?", (model, sealed, hint, hint, clock.now().isoformat(timespec="seconds"), user_id, provider))
        else:
            if provider != "claude_cli" and sealed is None:
                raise TwiggyError("KEY_REQUIRED", "Enter the API key for this provider.")
            conn.execute("INSERT INTO ai_connections (user_id, provider, model, secret, hint, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                         (user_id, provider, model, sealed, hint, clock.now().isoformat(timespec="seconds")))


def activate(user_id: str, provider: str | None) -> None:
    """Choose which connection answers this user. None: go back to the server's own setting."""
    with db.write() as conn:
        conn.execute("UPDATE ai_connections SET active = 0 WHERE user_id = ?", (user_id,))
        if provider and not conn.execute("UPDATE ai_connections SET active = 1 WHERE user_id = ? AND provider = ?",
                                         (user_id, provider)).rowcount:
            raise TwiggyError("NOT_CONNECTED", "Connect that provider first.", 404)


def remove(user_id: str, provider: str) -> None:
    with db.write() as conn:
        if not conn.execute("DELETE FROM ai_connections WHERE user_id = ? AND provider = ?", (user_id, provider)).rowcount:
            raise TwiggyError("NOT_CONNECTED", "There is no such connection.", 404)


def config_for(user_id: str, provider: str | None = None) -> ModelConfig:
    """The model that answers this user: their active connection (or the named one), else the server's setting."""
    with db.read() as conn:
        row = conn.execute("SELECT provider, model, secret FROM ai_connections WHERE user_id = ? AND "
                           + ("provider = ?" if provider else "active = 1"), (user_id, provider) if provider else (user_id,)).fetchone()
    if not row:
        if provider:
            raise TwiggyError("NOT_CONNECTED", "There is no such connection.", 404)
        default = server_default()
        if default.provider == "claude_cli" and not settings.claude_all_accounts:
            with db.read() as conn:
                mine = conn.execute("SELECT model FROM ai_connections WHERE provider = 'claude_cli' AND user_id = ?",
                                    (user_id,)).fetchone()
            if not mine:  # a Claude subscription serves the one account that connected it
                raise TwiggyError("CLAUDE_CLI_NOT_CONNECTED",
                                  "Connect your Claude subscription under Account, AI connection, first.", 409)
            return ModelConfig("claude_cli", mine["model"], effort="medium", source="user")
        return default
    name = row["provider"]
    if name == "claude_cli":
        return ModelConfig(name, row["model"], effort="medium", source="user")
    # base_url stays empty: a user's key only ever goes to that provider's own address
    return ModelConfig(name, row["model"], _open(user_id, name, row["secret"]), source="user")


async def test(config: ModelConfig) -> dict:
    """One real, tiny request through the same adapter chat uses."""
    if problem := config.problem():
        return {"ok": False, "problem": problem}
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0}
    started = time.perf_counter()

    async def ignore(_):
        pass

    talk = None
    try:
        talk = llm.conversation(config, "Reply with the single word ok.", [], "ok?", [], usage)
        await asyncio.wait_for(talk.step(ignore), 90)
    except llm.LLMError as error:
        return {"ok": False, "problem": str(error)}
    except (asyncio.TimeoutError, OSError):
        return {"ok": False, "problem": "no answer from the provider"}
    finally:
        if talk:
            await talk.close()
    return {"ok": True, "model": usage.get("model") or config.model, "latency_ms": round((time.perf_counter() - started) * 1000)}


def claude_status() -> dict:
    """What the CLI on this computer reports. No account name, address or token is read into the result."""
    global _status_cache
    if problem := claude_blocked():
        return {"enabled": False, "problem": problem}
    if _status_cache and time.monotonic() - _status_cache[0] < 30:
        return _status_cache[1]
    out = {"enabled": True, "installed": False, "logged_in": False, "models": list(claude_cli.MODELS)}
    try:
        run = lambda *a: subprocess.run([*claude_cli.command(), *a], env=claude_cli.clean_env(), capture_output=True,
                                        text=True, encoding="utf-8", timeout=30)
        out["version"] = run("--version").stdout.strip().split(" ")[0]
        out["installed"] = True
        status = json.loads(run("auth", "status").stdout or "{}")
        out["logged_in"] = bool(status.get("loggedIn")) and status.get("authMethod") == "claude.ai"
        out["plan"] = status.get("subscriptionType")
        if not out["logged_in"]:
            out["problem"] = "not signed in with a Claude subscription; run `claude auth login` in a terminal"
    except claude_cli.CLIError:
        out["problem"] = "the claude command was not found; install Claude Code"
    except (OSError, ValueError, subprocess.SubprocessError):
        out["problem"] = "the claude command did not answer"
    _status_cache = (time.monotonic(), out)
    return out
