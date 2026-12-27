"""Stage 3 lightweight dependency-free SQLite structured telemetry.

Design guarantees:
- Uses only Python stdlib + existing `app.db` SQLite connection helpers.
- Disabled by default (`GENIE_TELEMETRY_ENABLED=0`).
- Telemetry failure NEVER alters or blocks a cart mutation or order placement.
- Never stores API keys, bearer tokens, passwords, authorization headers, raw secrets,
  full raw prompts, or model completions by default.
- Stores a privacy-preserving SHA-256 hash prefix (`uh_...`) instead of raw user IDs/PII.
"""
from __future__ import annotations

import hashlib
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

_SENSITIVE_KEYS = frozenset({
    "api_key", "apikey", "x-api-key", "authorization", "proxy-authorization", "auth",
    "bearer", "password", "passwd", "secret", "secrets", "client_secret", "token",
    "access_token", "refresh_token", "id_token", "cookie", "set-cookie", "credential",
    "credentials", "prompt", "raw_prompt", "completion", "raw_completion", "messages",
    "raw_message", "email", "address", "delivery_address", "phone", "mobile", "lat", "lng",
})
_SECRET_VALUE_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-+/=]+|"
    r"(?<![A-Za-z0-9])(?:sk[-_][A-Za-z0-9._\-]{8,}|"
    r"nvapi[-_][A-Za-z0-9._\-]{8,}|"
    r"AIza[A-Za-z0-9._\-]{8,}|"
    r"gsk_[A-Za-z0-9._\-]{8,}|"
    r"xai[-_][A-Za-z0-9._\-]{8,}|"
    r"eyJ[A-Za-z0-9._\-]{10,}))"
)


def hash_user_id(user_id: str) -> str:
    """Privacy-preserving deterministic reference for telemetry correlation."""
    return "uh_" + hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()[:16]


def new_trace_id() -> str:
    return "trc_" + uuid.uuid4().hex[:16]


def new_turn_id() -> str:
    return "trn_" + uuid.uuid4().hex[:16]


def redact_value(value: Any) -> Any:
    """Recursively redact sensitive keys and credential-like strings."""
    if isinstance(value, str):
        return _SECRET_VALUE_RE.sub("[REDACTED]", value)
    if isinstance(value, dict):
        return redact_dict(value)
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    return value


def redact_dict(data: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in data.items():
        if str(key).strip().lower() in _SENSITIVE_KEYS:
            out[key] = "[REDACTED]"
        else:
            out[key] = redact_value(value)
    return out


def summarize_tool_ledger(ledger: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
    """Strip raw arguments and summarize tool execution status safely."""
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
            "name": str(entry.get("name") or "unknown")[:64],
            "ok": ok,
            "code": str(entry["code"])[:64] if entry.get("code") else None,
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
    return TraceRecord(
        trace_id=trace_id or new_trace_id(),
        turn_id=turn_id or new_turn_id(),
        conversation_id=str(conversation_id)[:64],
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
        latency_ms=int(latency_ms) if isinstance(latency_ms, (int, float)) and latency_ms >= 0 else None,
        error_category=safe_error,
        eval_case_id=eval_case_id[:64] if eval_case_id else None,
        awaiting_confirmation=bool(awaiting_confirmation),
    )


def record_trace(record: TraceRecord, *, force: bool = False) -> bool:
    """Persist one redacted trace row. Never raises; returns False on failure or when disabled."""
    if not force and not settings.telemetry_enabled:
        return False
    try:
        sanitized_tools = [redact_dict(t) for t in record.tools_invoked]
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
                    record.conversation_id,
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
                    record.eval_case_id,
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


def prune_traces(*, retention_days: int | None = None, now: float | None = None) -> int:
    """Delete traces older than `retention_days` (default: `settings.telemetry_retention_days`)."""
    days = settings.telemetry_retention_days if retention_days is None else max(0, int(retention_days))
    cutoff = (time.time() if now is None else now) - (days * 86400.0)
    with db.write() as conn:
        cur = conn.execute("DELETE FROM turn_traces WHERE created_at < ?", (cutoff,))
        return cur.rowcount
