"""One row per chat turn, for finding out how the assistant behaves. Off by default (GENIE_TELEMETRY_ENABLED=1).

Every stored field is a number, a yes or no, or a word from a fixed list. There is no redaction, because nothing free-form
is ever written: a value that is not on its list is left out. Accounts and chats are stored as pseudonyms made with a key
the operator supplies; without that key they are left out too. Pseudonyms are not anonymity: whoever has the key can
recompute them. Changing the key ends the link between old and new rows.

Rows are written on a worker thread, a few at a time, and dropped when it is busy. A failure here is logged and goes no
further."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, get_args

from .. import db
from ..config import DEFAULT_MODELS, settings
from ..errors import REFUSALS
from . import claude_cli, fsm, intent_frame, model_config, providers

log = logging.getLogger("twiggy.genie.telemetry")

TOOLS = frozenset({
    "search_restaurants", "get_menu", "get_suggestions", "add_to_cart", "update_cart_item", "replace_cart_item", "clear_cart",
    "apply_cart_changes", "change_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order", "get_order_history", "view_group_order"})
# what the planner, the state machine and the model calls answer with, besides the shop's own refusals
CODES = REFUSALS | frozenset("""
ALREADY_THERE AMBIGUOUS_COUNT AMBIGUOUS_ITEM AMBIGUOUS_OPERATION AUTH_ERROR BAD_ARGUMENTS CLI_ERROR CONFIRMATION_ID_MISMATCH
CONFIRMATION_REUSED CONNECTION_ERROR CONSTRAINT_CHANGED DIFFERENT_DISH DISH_ID_NAME_MISMATCH DUPLICATE_DISH_IN_BATCH DUPLICATE_EVENT
EFFECT_EXCEPTION EFFECT_FAILED EFFECT_IN_FLIGHT EFFECT_UNRESOLVED EMPTY_OPERATIONS EMPTY_RESPONSE ENOUGH_SEARCHING EXTRACTION_FAILED
HARMS_USER HOW_MANY INCOMPLETE_CHANGE INTERNAL_ERROR INTERRUPTED_TRANSITION INVALID_EFFECT_RESULT INVALID_EVENT_ID
INVALID_EXPECTED_VERSION INVALID_JSON INVALID_MAX_TOTAL INVALID_PREVIEW_PAYLOAD INVALID_PROVIDER_RESPONSE INVALID_TRANSITION
ITEM_NOT_FOUND ITEM_NOT_IN_CART MISSING_CART_VERSION MISSING_CONFIRMATION_ID MISSING_OK_FIELD MISSING_ORDER_ID MISSING_QUANTITY
MISSING_RECONFIRMATION_ID MISSING_TARGET MODEL_MISMATCH MULTIPLE_MUTATIONS_REFUSED NOTHING_CHANGED NOT_MILDER NOT_REQUESTED NOT_TRIED
NO_OP_REPLACE NO_PENDING_PREVIEW ONLY_LOOKING PROVIDER_REFUSAL PROVIDER_UNAVAILABLE QUANTITY_UNRESOLVED QUOTED_CONFIRMATION REPEATED_CALL
REPLACE_OR_ADD ROLLED_BACK SHADOW_ERROR SIDE_EFFECT_ERROR SUBSTITUTE_NEEDS_CONSENT TIMEOUT TOO_VAGUE TRANSPORT_ERROR TRUNCATED_RESPONSE
UNKNOWN_DISH_ID UNKNOWN_ERROR UNKNOWN_OUTCOME UNKNOWN_TOOL UNRESOLVED_ALLERGY UNSUPPORTED_ACTION UNSUPPORTED_BATCH_SIZE UNSUPPORTED_EVENT
UNSUPPORTED_MODEL UNSUPPORTED_PROVIDER UNVERIFIED_CONFIRMATION VALIDATION_ERROR WEAK_ACKNOWLEDGEMENT WHICH_LINE
HTTP_400 HTTP_404 HTTP_408 HTTP_413 HTTP_422 HTTP_429 HTTP_500 HTTP_502 HTTP_503 HTTP_504 HTTP_529
""".split())
PLANNERS = frozenset({"rules", "llm", "code", "fsm", "unavailable", "llm-error"})
INTENTS = frozenset(get_args(intent_frame.IntentCategory))
LANGUAGES = frozenset(get_args(intent_frame.LanguageTag))
PHASES = frozenset(get_args(fsm.ConversationPhase))
EVENTS = frozenset(get_args(fsm.EventKind))
MODES = frozenset(get_args(providers.StructuredOutputMode))
_MODELS = frozenset(DEFAULT_MODELS.values()) | frozenset(claude_cli.MODELS)
_ID = re.compile(r"tr[cn]_[a-z0-9_]{1,24}")
_CASE = re.compile(r"[a-z]{1,16}[0-9]{0,3}(?:[_-]{1,2}[0-9a-f]{1,8})?")  # an evaluation case: h16-08, intents__5


def one_of(value: Any, allowed: frozenset[str]) -> str | None:
    return value if isinstance(value, str) and value in allowed else None


def model_name(value: Any) -> str | None:
    """A model this code or its operator names. A user may type any text as their own model, so theirs is "other"."""
    if not value:
        return None
    return value if isinstance(value, str) and (value in _MODELS or value == settings.llm_model) else "other"


def _pseudonym(prefix: str, value: str | None) -> str:
    secret = settings.telemetry_hmac_secret
    if not secret or not value:
        return ""
    return prefix + hmac.new(secret.encode(), f"{prefix}{value}".encode(), hashlib.sha256).hexdigest()[:16]


def hash_user_id(user_id: str) -> str:
    """The account's pseudonym, or "" when the operator has supplied no key."""
    return _pseudonym("uh_", user_id)


def chat_ref(conversation_id: str | None) -> str:
    """The chat's pseudonym. The page chooses chat ids, so the id itself may hold anything."""
    return _pseudonym("ch_", conversation_id)


def new_trace_id() -> str:
    return "trc_" + uuid.uuid4().hex[:16]


def new_turn_id() -> str:
    return "trn_" + uuid.uuid4().hex[:16]


def summarize_tool_ledger(ledger: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
    """Name, success and code of each call: never its arguments."""
    calls = [{"name": one_of(e.get("name"), TOOLS), "ok": e.get("ok") is True, "code": one_of(e.get("code"), CODES)}
             for e in ledger or [] if isinstance(e, dict)][:64]
    good = sum(c["ok"] for c in calls)
    return calls, "none" if not calls else "ok" if good == len(calls) else "partial_error" if good else "error"


@dataclass(frozen=True)
class TraceRecord:
    trace_id: str
    turn_id: str
    chat: str
    user_ref: str
    created_at: float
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


def build_trace(*, conversation_id: str, user_id: str, trace_id: str | None = None, turn_id: str | None = None,
                intent_schema_version: str | None = None, intent_category: str | None = None, fsm_phase_before: str | None = None,
                fsm_phase_after: str | None = None, event_kind: str | None = None, ledger: list[dict[str, Any]] | None = None,
                provider: str | None = None, model: str | None = None, planner: str | None = None, latency_ms: int | None = None,
                error_category: str | None = None, eval_case_id: str | None = None, awaiting_confirmation: bool = False,
                created_at: float | None = None) -> TraceRecord:
    """The only way to make a row, so nothing reaches the table without passing its list."""
    calls, status = summarize_tool_ledger(ledger or [])
    known = lambda pattern, value: isinstance(value, str) and bool(pattern.fullmatch(value))  # noqa: E731
    return TraceRecord(
        trace_id=trace_id if known(_ID, trace_id) else new_trace_id(),
        turn_id=turn_id if known(_ID, turn_id) else new_turn_id(),
        chat=chat_ref(conversation_id), user_ref=hash_user_id(user_id), created_at=created_at or time.time(),
        intent_schema_version=one_of(intent_schema_version, frozenset({intent_frame.INTENT_FRAME_SCHEMA_VERSION})),
        intent_category=one_of(intent_category, INTENTS), fsm_phase_before=one_of(fsm_phase_before, PHASES),
        fsm_phase_after=one_of(fsm_phase_after, PHASES), event_kind=one_of(event_kind, EVENTS),
        tools_invoked=tuple(calls), tool_status=status,
        provider=one_of(provider, frozenset(model_config.PROVIDERS)), model=model_name(model), planner=one_of(planner, PLANNERS),
        latency_ms=int(latency_ms) if isinstance(latency_ms, (int, float)) and not isinstance(latency_ms, bool) and 0 <= latency_ms < 1e9 else None,
        error_category=one_of(error_category, CODES), eval_case_id=eval_case_id if known(_CASE, eval_case_id) else None,
        awaiting_confirmation=awaiting_confirmation is True)


def record_trace(record: TraceRecord, *, force: bool = False) -> bool:
    """Save one row. False when switched off or on any failure; it never raises."""
    if not force and not settings.telemetry_enabled:
        return False
    try:
        with db.write() as conn:
            conn.execute(
                "INSERT INTO turn_traces (trace_id, turn_id, conversation_id, user_ref, created_at, intent_schema_version, intent_category, "
                "fsm_phase_before, fsm_phase_after, event_kind, tools_invoked, tool_status, provider, model, planner, latency_ms, "
                "error_category, eval_case_id, awaiting_confirmation) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (record.trace_id, record.turn_id, record.chat, record.user_ref, record.created_at, record.intent_schema_version,
                 record.intent_category, record.fsm_phase_before, record.fsm_phase_after, record.event_kind, json.dumps(record.tools_invoked),
                 record.tool_status, record.provider, record.model, record.planner, record.latency_ms, record.error_category,
                 record.eval_case_id, int(record.awaiting_confirmation)))
        return True
    except Exception as exc:
        log.warning("telemetry row not saved (%s)", type(exc).__name__)
        return False


MAX_WAITING = 8
_waiting: set[asyncio.Task] = set()


def note_turn(user_id: str, conversation_id: str, done: dict) -> bool:
    """Save a finished turn in the background. False if it was dropped: the chat never waits for this."""
    try:
        if not settings.telemetry_enabled or len(_waiting) >= MAX_WAITING:
            return False
        machine = done.get("fsm") or {}
        record = build_trace(conversation_id=conversation_id, user_id=user_id, ledger=done.get("ledger"), provider=done.get("provider"),
                             model=done.get("model"), planner=done.get("planner"), latency_ms=done.get("latency_ms"),
                             event_kind=machine.get("event"), error_category=machine.get("code"),
                             awaiting_confirmation=done.get("awaiting_confirmation"))
        task = asyncio.create_task(asyncio.to_thread(record_trace, record))
        _waiting.add(task)
        task.add_done_callback(_waiting.discard)
        return True
    except Exception as exc:
        log.warning("telemetry skipped (%s)", type(exc).__name__)
        return False


async def drain(timeout: float = 5.0) -> None:
    """At shutdown: let the rows on their way finish, but not for long."""
    if _waiting:
        await asyncio.wait(set(_waiting), timeout=timeout)


def query_traces(*, conversation_id: str | None = None, eval_case_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    clauses, params = [], []
    if conversation_id:
        if not (ref := chat_ref(conversation_id)):
            return []
        clauses.append("conversation_id = ?")
        params.append(ref)
    if eval_case_id:
        clauses.append("eval_case_id = ?")
        params.append(eval_case_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        rows = conn.execute(f"SELECT * FROM turn_traces {where} ORDER BY created_at DESC LIMIT ?", (*params, max(1, min(int(limit), 500)))).fetchall()
    return [{**dict(r), "tools_invoked": json.loads(r["tools_invoked"]), "awaiting_confirmation": bool(r["awaiting_confirmation"])} for r in rows]


def _prune(table: str, retention_days: int | None, now: float | None, batch_size: int) -> int:
    days = settings.telemetry_retention_days if retention_days is None else max(0, int(retention_days))
    cutoff = (time.time() if now is None else now) - days * 86400.0
    with db.write() as conn:
        return conn.execute(f"DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE created_at < ? ORDER BY created_at LIMIT ?)",
                            (cutoff, max(1, int(batch_size)))).rowcount


def prune_traces(*, retention_days: int | None = None, now: float | None = None, batch_size: int = 500) -> int:
    return _prune("turn_traces", retention_days, now, batch_size)


def prune_shadow_logs(*, retention_days: int | None = None, now: float | None = None, batch_size: int = 500) -> int:
    return _prune("intent_shadow_logs", retention_days, now, batch_size)


def prune_all(*, retention_days: int | None = None, now: float | None = None, batch_size: int = 500, batches: int = 100) -> dict[str, int]:
    """Both tables, in short transactions of `batch_size`. One failing does not stop the other, and nothing is raised."""
    deleted = {"turn_traces": 0, "intent_shadow_logs": 0}
    for table, prune in (("turn_traces", prune_traces), ("intent_shadow_logs", prune_shadow_logs)):
        try:
            for _ in range(batches):
                gone = prune(retention_days=retention_days, now=now, batch_size=batch_size)
                deleted[table] += gone
                if gone < batch_size:
                    break
        except Exception as exc:
            log.warning("%s retention failed (%s)", table, type(exc).__name__)
    return deleted
