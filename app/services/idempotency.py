"""Safe retries. A write carrying a key happens at most once, and asking again returns what it first answered.

The key, the change and its result are committed by one transaction. A crash before the commit leaves neither; a reply
lost after it is recovered by repeating the request. Only committed outcomes are stored: a refusal changed nothing, so
the same request may be tried again under the same key."""
from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Callable, NamedTuple

from .. import db
from ..config import settings
from ..errors import TwiggyError

_KEY = re.compile(r"[A-Za-z0-9_.:-]{8,128}")


class Outcome(NamedTuple):
    result: dict
    replayed: bool


def request_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _row(conn, actor_id: str, operation: str, key: str):
    return conn.execute("SELECT * FROM idempotency_records WHERE actor_id = ? AND operation = ? AND key = ?",
                        (actor_id, operation, key)).fetchone()


def _replay(row) -> Outcome:
    stored = json.loads(row["response"])
    if row["status"] == "continuation":  # such as "confirm again": the same second id, not another one
        error = stored["error"]
        raise TwiggyError(error["code"], error["message"], stored["status"], **error["details"])
    return Outcome(stored, True)


def run(actor_id: str, operation: str, key: str | None, payload: dict, work: Callable[[], dict]) -> Outcome:
    """`work()` once per (actor, operation, key). Its own `db.write()` blocks join this transaction."""
    if key is None:
        if settings.require_idempotency_key:
            raise TwiggyError("IDEMPOTENCY_KEY_REQUIRED", "Send an idempotency key with this write: any unique text of 8 to 128 "
                              "letters, digits or _ . : - and the same one again if you retry. Nothing was changed.", 400)
        return Outcome(work(), False)
    if not _KEY.fullmatch(key):
        raise TwiggyError("INVALID_IDEMPOTENCY_KEY", "An idempotency key is 8 to 128 letters, digits or _ . : - characters.", 422)
    digest, started = request_hash(payload), time.time()
    failure: TwiggyError | None = None
    with db.unit() as conn:  # holds the write lock, so a second request with this key waits here and then finds the row
        row = _row(conn, actor_id, operation, key)
        if row and row["status"] == "abandoned":
            raise TwiggyError("IDEMPOTENCY_KEY_ABANDONED", "This request was given up on and was not applied. Use a new key.", 409)
        if row and row["request_hash"] not in (None, digest):
            raise TwiggyError("IDEMPOTENCY_KEY_REUSED", "This idempotency key was already used with different arguments. "
                                                        "Use a new key for a new request. Nothing was changed.", 409)
        if row and row["status"] != "reserved":
            return _replay(row)
        try:
            result, status = work(), "succeeded"
            response = result
        except TwiggyError as error:
            if not error.committed:
                raise
            failure, status = error, "continuation"
            response = {"error": error.to_dict(), "status": error.status}
        conn.execute(
            "INSERT INTO idempotency_records (actor_id, operation, key, request_hash, status, response, created_at, completed_at) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (actor_id, operation, key) DO UPDATE SET request_hash = excluded.request_hash, "
            "status = excluded.status, response = excluded.response, completed_at = excluded.completed_at",
            (actor_id, operation, key, digest, status, json.dumps(response, ensure_ascii=False), started, time.time()))
    if failure:
        raise failure
    return Outcome(result, False)


def reserve(actor_id: str, operation: str, key: str, conversation_id: str | None) -> None:
    """Save Genie's key before the request is sent."""
    with db.write() as conn:
        conn.execute("INSERT OR IGNORE INTO idempotency_records (actor_id, operation, key, status, conversation_id, created_at) "
                     "VALUES (?,?,?,'reserved',?,?)", (actor_id, operation, key, conversation_id, time.time()))


def settle(actor_id: str, operation: str, key: str) -> dict | None:
    """After an uncertain reply: the committed answer, or None once it is certain the request never applied. From then on a
    copy of it still on its way is refused. A stored continuation comes back as {"error": ...}."""
    with db.write() as conn:
        row = _row(conn, actor_id, operation, key)
        if row and row["response"]:
            return json.loads(row["response"])
        conn.execute("INSERT INTO idempotency_records (actor_id, operation, key, status, created_at, completed_at) "
                     "VALUES (?,?,?,'abandoned',?,?) ON CONFLICT (actor_id, operation, key) DO UPDATE SET status = 'abandoned', "
                     "completed_at = excluded.completed_at", (actor_id, operation, key, time.time(), time.time()))
        return None


def abandon_reserved(actor_id: str, conversation_id: str) -> int:
    """Writes of an earlier turn that died before they were applied: they may no longer arrive late."""
    with db.write() as conn:
        return conn.execute("UPDATE idempotency_records SET status = 'abandoned', completed_at = ? WHERE status = 'reserved' "
                            "AND conversation_id = ? AND actor_id = ?", (time.time(), conversation_id, actor_id)).rowcount


def prune(now: float | None = None, batch: int = 500) -> int:
    """Forget old keys, a bounded number at a time. A key repeated after that is a new request."""
    cutoff = (now or time.time()) - settings.idempotency_retention_hours * 3600
    with db.write() as conn:
        return conn.execute("DELETE FROM idempotency_records WHERE rowid IN (SELECT rowid FROM idempotency_records "
                            "WHERE created_at < ? ORDER BY created_at LIMIT ?)", (cutoff, batch)).rowcount
