"""Stage 3 lightweight dependency-free SQLite structured telemetry.

Design guarantees:
- Uses only Python stdlib + existing `app.db` SQLite connection helpers.
- Disabled by default (`GENIE_TELEMETRY_ENABLED=0`).
- Telemetry failure NEVER alters or blocks a cart mutation or order placement.
- Uses an allow-list for persisted trace fields and IDs, plus recursive secret/PII redaction.
  NOTE: Regex/key-list redaction reduces leakage risk but CANNOT guarantee removal of all PII.
- Uses keyed HMAC-SHA256 (`uh_...`) for `user_ref` pseudonymization (NOT anonymization).
  The secret (`TELEMETRY_HMAC_SECRET` or `.telemetry_secret`) is kept outside the SQLite DB.
  Rotating that secret intentionally breaks historical `user_ref` correlation across rotations.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from .. import db
from ..config import settings

log = logging.getLogger("twiggy.genie.telemetry")

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SAFE_EVAL_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")

_SENSITIVE_KEYS = frozenset({
    "api_key", "apikey", "x-api-key", "authorization", "proxy-authorization", "auth",
    "bearer", "password", "passwd", "secret", "secrets", "client_secret", "token",
    "access_token", "refresh_token", "id_token", "session_token", "confirmation_id",
    "reconfirmation_id", "cookie", "set-cookie", "credential", "credentials",
    "prompt", "raw_prompt", "completion", "raw_completion", "messages", "raw_message",
    "email", "address", "delivery_address", "phone", "mobile", "lat", "lng",
})
_SENSITIVE_KEY_SUFFIXES = (
    "_api_key", "_apikey", "_secret", "_token", "_password", "_passwd",
    "_confirmation_id", "_authorization", "_credential", "_credentials",
)

_SECRET_VALUE_RE = re.compile(
    r"(?:"
    r"Bearer\s+[A-Za-z0-9._\-+/=]+|"
    r"Basic\s+[A-Za-z0-9+/=]{6,}|"
    r"(?<![A-Za-z0-9])(?:sk[-_][A-Za-z0-9._\-]{8,}|"
    r"nvapi[-_][A-Za-z0-9._\-]{8,}|"
    r"AIza[A-Za-z0-9._\-]{8,}|"
    r"gsk_[A-Za-z0-9._\-]{8,}|"
    r"xai[-_][A-Za-z0-9._\-]{8,}|"
    r"gh[pousr]_[A-Za-z0-9_]{10,}|"
    r"github_pat_[A-Za-z0-9_]{10,}|"
    r"eyJ[A-Za-z0-9._\-]{10,}|"
    r"(?:cnf|rcf)_[A-Za-z0-9_\-]{8,})|"
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"
    r")"
)
_URL_USERINFO_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.\-]*://)([^/\s:@]+):([^/\s@]+)@")
_URL_QUERY_SECRET_RE = re.compile(
    r"([?&](?:api_key|apikey|token|access_token|refresh_token|id_token|secret|password|passwd|auth|key)=)[^&\s#]+",
    re.IGNORECASE,
)
_INLINE_KV_SECRET_RE = re.compile(
    r"\b(password|passwd|secret|api_key|apikey|token|session_token)\s*=\s*[^\s,;\"']+",
    re.IGNORECASE,
)


def _is_sensitive_key(key: Any) -> bool:
    low = str(key).strip().lower()
    return low in _SENSITIVE_KEYS or low.endswith(_SENSITIVE_KEY_SUFFIXES)


def _redact_string(text: str) -> str:
    cleaned = _URL_USERINFO_RE.sub(r"\1[REDACTED]:[REDACTED]@", text)
    cleaned = _URL_QUERY_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _INLINE_KV_SECRET_RE.sub(r"\1=[REDACTED]", cleaned)
    cleaned = _SECRET_VALUE_RE.sub("[REDACTED]", cleaned)
    return cleaned


def _sanitize_id(value: str | None, *, allow_eval_chars: bool = False) -> str | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    pattern = _SAFE_EVAL_ID_RE if allow_eval_chars else _SAFE_ID_RE
    if not pattern.fullmatch(raw) or _SECRET_VALUE_RE.search(raw):
        return "[REDACTED_ID]"
    return raw


def hash_user_id(user_id: str) -> str:
    """Keyed HMAC-SHA256 pseudonymization for trace correlation (NOT anonymization)."""
    secret = settings.telemetry_hmac_secret.encode("utf-8")
    digest = hmac.new(secret, str(user_id).encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    return "uh_" + digest


def new_trace_id() -> str:
    return "trc_" + uuid.uuid4().hex[:16]


def new_turn_id() -> str:
    return "trn_" + uuid.uuid4().hex[:16]


def redact_value(value: Any) -> Any:
    """Recursively redact sensitive keys, credential-like strings, URLs, and exception objects."""
    if isinstance(value, BaseException):
        return f"{type(value).__name__}: {_redact_string(str(value))}"
    if isinstance(value, str):
        return _redact_string(value)
    if isinstance(value, dict):
        return redact_dict(value)
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item) for item in value)
    return value


def redact_dict(data: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in data.items():
        if _is_sensitive_key(key):
            out[key] = "[REDACTED]"
        else:
            out[key] = redact_value(value)
    return out


def summarize_tool_ledger(ledger: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
    """Allow-list only `{name, ok, code}` from tool ledger entries; strip all arguments."""
    invoked: list[dict[str, Any]] = []
    ok_count = 0
    err_count = 0
    for entry in ledger or []:
        if not isinstance(entry, dict):
            continue
        ok = bool(entry.get("ok"))
        if ok:
            ok_count += 1
        else:
            err_count += 1
        invoked.append({
            "name": str(redact_value(entry.get("name") or "unknown"))[:64],
            "ok": ok,
            "code": str(redact_value(entry["code"]))[:64] if entry.get("code") else None,
        })
    if not invoked:
        return invoked, "none"
    if err_count == 0:
        return invoked, "ok"
    if ok_count == 0:
        return invoked, "error"
    return invoked, "partial_error"


@dataclass(frozen=True)
class TraceRecord:
    trace_id: str
    turn_id: str
    conversation_id: str
    user_ref: str
    created_at: float = field(default_factory=time.time)
    intent_schema_version: str | None = None
    intent_category: str | None = None
    fsm_phase_before: str | None = None
    fsm_phase_after: str | None = None
    event_kind: str | None = None
    tools_invoked: tuple[dict[str, Any], ...] = ()
    tool_status: str = "none"
    provider: str | None = None
    model: str | None = None
    planner: str | None = None
    latency_ms: int | None = None
    error_category: str | None = None
    eval_case_id: str | None = None
    awaiting_confirmation: bool = False


def build_trace(
    *,
    conversation_id: str,
    user_id: str,
    trace_id: str | None = None,
    turn_id: str | None = None,
    intent_schema_version: str | None = None,
    intent_category: str | None = None,
    fsm_phase_before: str | None = None,
    fsm_phase_after: str | None = None,
    event_kind: str | None = None,
    ledger: list[dict[str, Any]] | None = None,
    provider: str | None = None,
    model: str | None = None,
    planner: str | None = None,
    latency_ms: int | None = None,
    error_category: str | None = None,
    eval_case_id: str | None = None,
    awaiting_confirmation: bool = False,
) -> TraceRecord:
    invoked, status = summarize_tool_ledger(ledger or [])
    safe_error = str(redact_value(error_category))[:64] if error_category else None
    safe_provider = str(redact_value(provider))[:40] if provider else None
    safe_model = str(redact_value(model))[:80] if model else None
    safe_convo = _sanitize_id(conversation_id) or "[REDACTED_ID]"
    safe_eval = _sanitize_id(eval_case_id, allow_eval_chars=True)
    return TraceRecord(
        trace_id=_sanitize_id(trace_id) or new_trace_id(),
        turn_id=_sanitize_id(turn_id) or new_turn_id(),
        conversation_id=safe_convo,
        user_ref=hash_user_id(user_id),
        created_at=time.time(),
        intent_schema_version=intent_schema_version[:16] if intent_schema_version else None,
        intent_category=intent_category[:40] if intent_category else None,
        fsm_phase_before=fsm_phase_before[:40] if fsm_phase_before else None,
        fsm_phase_after=fsm_phase_after[:40] if fsm_phase_after else None,
        event_kind=event_kind[:40] if event_kind else None,
        tools_invoked=tuple(redact_dict(t) for t in invoked),
        tool_status=status,
        provider=safe_provider,
        model=safe_model,
        planner=planner[:24] if planner else None,
        latency_ms=int(latency_ms) if isinstance(latency_ms, (int, float)) and not isinstance(latency_ms, bool) and latency_ms >= 0 else None,
        error_category=safe_error,
        eval_case_id=safe_eval,
        awaiting_confirmation=bool(awaiting_confirmation),
    )


def record_trace(record: TraceRecord, *, force: bool = False) -> bool:
    """Persist one redacted trace row. Never raises; returns False on failure or when disabled."""
    if not force and not settings.telemetry_enabled:
        return False
    try:
        sanitized_tools = [
            {"name": str(redact_value(t.get("name", "unknown")))[:64], "ok": bool(t.get("ok")), "code": str(redact_value(t["code"]))[:64] if t.get("code") else None}
            for t in record.tools_invoked
            if isinstance(t, dict)
        ]
        safe_convo = _sanitize_id(record.conversation_id) or "[REDACTED_ID]"
        safe_eval = _sanitize_id(record.eval_case_id, allow_eval_chars=True)
        with db.write() as conn:
            conn.execute(
                """INSERT INTO turn_traces (
                    trace_id, turn_id, conversation_id, user_ref, created_at,
                    intent_schema_version, intent_category, fsm_phase_before, fsm_phase_after,
                    event_kind, tools_invoked, tool_status, provider, model, planner,
                    latency_ms, error_category, eval_case_id, awaiting_confirmation
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    record.trace_id,
                    record.turn_id,
                    safe_convo,
                    record.user_ref,
                    record.created_at,
                    record.intent_schema_version,
                    record.intent_category,
                    record.fsm_phase_before,
                    record.fsm_phase_after,
                    record.event_kind,
                    json.dumps(sanitized_tools, ensure_ascii=False),
                    record.tool_status,
                    redact_value(record.provider),
                    redact_value(record.model),
                    record.planner,
                    record.latency_ms,
                    redact_value(record.error_category),
                    safe_eval,
                    1 if record.awaiting_confirmation else 0,
                ),
            )
        return True
    except Exception as exc:
        log.warning("telemetry write failed safely (%s)", type(exc).__name__)
        return False


def query_traces(
    *,
    conversation_id: str | None = None,
    eval_case_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if conversation_id:
        clauses.append("conversation_id = ?")
        params.append(conversation_id)
    if eval_case_id:
        clauses.append("eval_case_id = ?")
        params.append(eval_case_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    bounded = max(1, min(int(limit), 500))
    with db.read() as conn:
        rows = conn.execute(
            f"SELECT * FROM turn_traces {where} ORDER BY created_at DESC LIMIT ?",
            (*params, bounded),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["tools_invoked"] = json.loads(item["tools_invoked"])
        item["awaiting_confirmation"] = bool(item["awaiting_confirmation"])
        out.append(item)
    return out


def prune_traces(*, retention_days: int | None = None, now: float | None = None, batch_size: int = 500) -> int:
    """Delete up to `batch_size` turn traces older than `retention_days`."""
    days = settings.telemetry_retention_days if retention_days is None else max(0, int(retention_days))
    limit = max(1, int(batch_size))
    cutoff = (time.time() if now is None else now) - (days * 86400.0)
    with db.write() as conn:
        cur = conn.execute(
            "DELETE FROM turn_traces WHERE rowid IN ("
            "SELECT rowid FROM turn_traces WHERE created_at < ? ORDER BY created_at LIMIT ?"
            ")",
            (cutoff, limit),
        )
        return cur.rowcount


def prune_shadow_logs(*, retention_days: int | None = None, now: float | None = None, batch_size: int = 500) -> int:
    """Delete up to `batch_size` shadow intent logs older than `retention_days`."""
    days = settings.telemetry_retention_days if retention_days is None else max(0, int(retention_days))
    limit = max(1, int(batch_size))
    cutoff = (time.time() if now is None else now) - (days * 86400.0)
    with db.write() as conn:
        cur = conn.execute(
            "DELETE FROM intent_shadow_logs WHERE rowid IN ("
            "SELECT rowid FROM intent_shadow_logs WHERE created_at < ? ORDER BY created_at LIMIT ?"
            ")",
            (cutoff, limit),
        )
        return cur.rowcount


def prune_all(*, retention_days: int | None = None, now: float | None = None, batch_size: int = 500) -> dict[str, int]:
    """Bounded retention cleanup for both `turn_traces` and `intent_shadow_logs` (P2-7).

    Never raises; telemetry maintenance must not affect commerce or chat turns.
    """
    deleted = {"turn_traces": 0, "intent_shadow_logs": 0}
    try:
        deleted["turn_traces"] = prune_traces(retention_days=retention_days, now=now, batch_size=batch_size)
    except Exception as exc:
        log.warning("turn_traces retention cleanup failed safely (%s)", type(exc).__name__)
    try:
        deleted["intent_shadow_logs"] = prune_shadow_logs(retention_days=retention_days, now=now, batch_size=batch_size)
    except Exception as exc:
        log.warning("intent_shadow_logs retention cleanup failed safely (%s)", type(exc).__name__)
    return deleted
