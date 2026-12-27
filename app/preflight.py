"""What must be right before a hosted server starts, and one server per database.

    python -m app.preflight      # prints what is wrong or worth knowing; exit code 1 when the server would refuse to start

No value of any setting is ever printed."""
from __future__ import annotations

import base64
import os
import sys
import time

from .config import Settings, env, settings

MIN_SECRET = 32


def _weak(secret: str) -> bool:
    return len(secret) < MIN_SECRET or len(set(secret)) < 12 or any(w in secret.lower() for w in ("change-me", "changeme", "your-secret", "example"))


def problems() -> list[str]:
    """Reasons a hosted server must not start. Always empty in development."""
    if not settings.hosted:
        return []
    found = []
    for name in sorted(n for n, value in vars(Settings).items() if isinstance(value, property)):
        if name not in ("jwt_secret", "llm_problem"):
            try:
                getattr(settings, name)
            except Exception as exc:
                found.append(f"The setting behind `{name}` cannot be read ({type(exc).__name__}).")
    if not env("JWT_SECRET"):
        found.append("JWT_SECRET is not set. Set it to at least 32 random characters.")
    elif _weak(env("JWT_SECRET")):
        found.append("JWT_SECRET is too short or looks like a placeholder. Use at least 32 random characters.")
    if not settings.allowed_hosts:
        found.append("MCP_ALLOWED_HOSTS is not set. Set it to the public host name, e.g. twiggy.example.com.")
    if key := settings.secrets_key:
        try:
            good = len(base64.b64decode(key, validate=True)) == 32
        except ValueError:
            good = False
        if not good:
            found.append("TWIGGY_SECRETS_KEY must be 32 random bytes in base64.")
    if settings.local_claude:
        found.append("TWIGGY_LOCAL_CLAUDE is for your own computer only. Remove it.")
    workers = env("WEB_CONCURRENCY", "1")
    if workers != "1":
        found.append("WEB_CONCURRENCY must be 1: chat locks and rate limits live in one process.")
    folder = settings.db_path.parent
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if not os.access(folder, os.W_OK):
            found.append("The database folder is not writable.")
    except OSError as exc:
        found.append(f"The database folder cannot be made ({type(exc).__name__}).")
    return found


def warnings() -> list[str]:
    """Choices that are allowed but should be made knowingly."""
    if not settings.hosted:
        return []
    found = []
    if settings.eval_token_enabled:
        found.append("EVAL_TOKEN_ENABLED=1: anyone can create an account and get a token without signing up. For grading only.")
    if not settings.require_idempotency_key:
        found.append("REQUIRE_IDEMPOTENCY_KEY=0: a client that sends no key can order twice when it retries after a lost reply.")
    if settings.genie_planner == "llm" and settings.llm_problem:
        found.append("The chat has no model of its own: only users who add their own key can chat.")
    if settings.genie_planner == "rules":
        found.append("GENIE_PLANNER=rules: the chat runs without a language model.")
    if not settings.secrets_key:
        found.append("TWIGGY_SECRETS_KEY is not set: users cannot store their own API keys.")
    if settings.telemetry_enabled and not settings.telemetry_hmac_secret:
        found.append("Telemetry has no usable TELEMETRY_HMAC_SECRET: rows will not say which rows belong together.")
    if settings.fsm_enabled:
        found.append("GENIE_FSM_ENABLED=1: the state machine path is experimental.")
    return found


_held = None


def hold_the_database(wait: float = 15.0) -> None:
    """Keep a second server off the same database for as long as this process lives; the system lets go when it ends.
    A restart overlaps with the old process for a moment, so this waits before giving up."""
    global _held
    if _held is not None and _held.name == str(settings.db_path) + ".lock":
        return
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(str(settings.db_path) + ".lock", "a+b")
    deadline = time.monotonic() + wait
    while True:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.monotonic() >= deadline:
                handle.close()
                raise RuntimeError("Another Twiggy server is using this database. Run one instance with one worker.") from None
            time.sleep(0.2)
    if _held is not None:
        _held.close()
    _held = handle


def let_go() -> None:
    global _held
    if _held is not None:
        _held.close()
        _held = None


def main() -> int:
    bad = problems()
    for line in bad:
        print(f"PROBLEM  {line}")
    for line in warnings():
        print(f"WARNING  {line}")
    if not settings.hosted:
        print("Not a hosted server (TWIGGY_ENV is not production): nothing is required.")
    elif not bad:
        print("The server can start.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
