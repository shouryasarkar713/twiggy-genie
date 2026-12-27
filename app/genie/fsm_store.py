"""Stage 2 optimistic-concurrency persistence, durable effect ledger, and safe execution helpers.

Design rules:
- Uses the existing SQLite `db.read()` / `db.write()` helpers, additive `conversation_versions`
  (preserving the 4-column `conversations` table shape for rollback compatibility), and additive
  `fsm_effects` for durable pending-effect tracking and event-id deduplication.
- Never holds a database transaction open across model or network calls.
- Protects against concurrent updates and last-writer-wins corruption via CAS on `version`.
- Never blindly replays uncertain non-idempotent effects after a timeout or process restart.
- Requires explicit `result.get("ok") is True` for success; never treats missing `ok` as success.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import asdict, dataclass, replace
from typing import Any, Awaitable, Callable, Iterable, Literal

from .. import db
from ..errors import TwiggyError
from .fsm import ConversationState, Effect, PendingEffect

EffectHandler = Callable[[Effect], Awaitable[dict]]
EffectOutcome = Literal["succeeded", "continuation", "failed", "unknown"]

_MUTATING_TOOLS = frozenset({
    "place_order",
    "change_cart",
    "apply_cart_changes",
    "add_to_cart",
    "update_cart_item",
    "replace_cart_item",
    "clear_cart",
    "cancel_order",
})
_UNKNOWN_ERROR_CODES = frozenset({
    "TIMEOUT",
    "CONNECTION_ERROR",
    "TRANSPORT_ERROR",
    "INTERNAL_ERROR",
    "UNKNOWN_OUTCOME",
    "EFFECT_EXCEPTION",
    "INVALID_EFFECT_RESULT",
    "MISSING_OK_FIELD",
})


class OptimisticConcurrencyError(TwiggyError):
    """Raised when a conversation row's version no longer matches expected_version."""

    def __init__(self, conversation_id: str, expected_version: int):
        super().__init__(
            "CONVERSATION_VERSION_CONFLICT",
            "Conversation state changed concurrently; reload and retry.",
            409,
            conversation_id=conversation_id,
            expected_version=expected_version,
        )


class DuplicateEffectEventError(TwiggyError):
    """Raised when a different effect_id attempts to reuse a recorded (conversation_id, event_id)."""

    def __init__(self, conversation_id: str, event_id: str):
        super().__init__(
            "DUPLICATE_EFFECT_EVENT",
            "An effect for this event_id was already recorded for this conversation.",
            409,
            conversation_id=conversation_id,
            event_id=event_id,
        )


class EffectClaimedError(TwiggyError):
    """Another worker holds this effect's lease."""

    def __init__(self, conversation_id: str, event_id: str):
        super().__init__("EFFECT_CLAIMED", "Another worker is carrying out this change.", 409, conversation_id=conversation_id, event_id=event_id)


def _serialize_pending_effect(effect: PendingEffect | None) -> dict | None:
    if effect is None:
        return None
    return {
        "effect_id": effect.effect_id,
        "event_id": effect.event_id,
        "effect_type": effect.effect_type,
        "arguments": list(effect.arguments),
        "confirmation_id": effect.confirmation_id,
        "expected_cart_version": effect.expected_cart_version,
        "status": effect.status,
        "result_summary": effect.result_summary,
        "reconciliation_note": effect.reconciliation_note,
    }


def _deserialize_pending_effect(raw: dict | None) -> PendingEffect | None:
    if not isinstance(raw, dict) or not raw.get("effect_id") or not raw.get("event_id"):
        return None
    raw_args = raw.get("arguments") or ()
    args_tuple = tuple((str(k), v) for k, v in raw_args if isinstance(k, str)) if isinstance(raw_args, (list, tuple)) else ()
    return PendingEffect(
        effect_id=str(raw["effect_id"]),
        event_id=str(raw["event_id"]),
        effect_type=str(raw.get("effect_type") or ""),
        arguments=args_tuple,
        confirmation_id=raw.get("confirmation_id"),
        expected_cart_version=raw.get("expected_cart_version"),
        status=raw.get("status", "unknown"),
        result_summary=raw.get("result_summary"),
        reconciliation_note=raw.get("reconciliation_note"),
    )


def serialize_state(state: ConversationState) -> dict:
    data = asdict(state)
    data["processed_event_ids"] = list(state.processed_event_ids)
    data["pending_effect"] = _serialize_pending_effect(state.pending_effect)
    return data


def deserialize_state(raw: dict | None) -> ConversationState:
    if not isinstance(raw, dict):
        return ConversationState()
    return ConversationState(
        phase=raw.get("phase", "IDLE"),
        version=int(raw.get("version", 0)),
        pending_confirmation_id=raw.get("pending_confirmation_id"),
        pending_reconfirmation_id=raw.get("pending_reconfirmation_id"),
        pending_total=raw.get("pending_total"),
        pending_cart_version=raw.get("pending_cart_version"),
        pending_expires_at=raw.get("pending_expires_at"),
        active_restaurant_id=raw.get("active_restaurant_id"),
        last_order_id=raw.get("last_order_id"),
        clarification_reason=raw.get("clarification_reason"),
        clarification_kind=raw.get("clarification_kind"),
        last_error_code=raw.get("last_error_code"),
        last_event_id=raw.get("last_event_id"),
        processed_event_ids=tuple(str(x) for x in (raw.get("processed_event_ids") or ())[-32:]),
        has_unresolved_allergy=bool(raw.get("has_unresolved_allergy", False)),
        active_max_total=raw.get("active_max_total"),
        standing_max_total=raw.get("standing_max_total"),
        in_flight_event_id=raw.get("in_flight_event_id"),
        pending_effect=_deserialize_pending_effect(raw.get("pending_effect")),
    )


def has_recorded_effect_event(conversation_id: str, event_id: str) -> bool:
    """Check durable `fsm_effects` table for a previously recorded event_id (beyond the 32-event ring window)."""
    with db.read() as conn:
        row = conn.execute(
            "SELECT 1 FROM fsm_effects WHERE conversation_id = ? AND event_id = ?",
            (conversation_id, event_id),
        ).fetchone()
    return row is not None


def get_effect_record(conversation_id: str, event_id: str) -> dict[str, Any] | None:
    with db.read() as conn:
        row = conn.execute(
            "SELECT * FROM fsm_effects WHERE conversation_id = ? AND event_id = ?",
            (conversation_id, event_id),
        ).fetchone()
    if not row:
        return None
    out = dict(row)
    out["arguments"] = json.loads(out["arguments"])
    return out


def recover_interrupted(state: ConversationState) -> ConversationState:
    """Fail closed after a process restart when an effectful turn was interrupted mid-flight.

    Preserves `confirmation_id`, `expected_cart_version`, and `pending_effect` (marked `unknown`)
    so reconciliation can inspect authoritative records without blind replay or losing the ID.
    """
    has_pending = state.pending_effect is not None and state.pending_effect.status == "pending"
    if not state.in_flight_event_id and not has_pending:
        return state
    updated_effect = (
        replace(
            state.pending_effect,
            status="unknown",
            reconciliation_note="Interrupted mid-flight; reconcile before retrying.",
        )
        if state.pending_effect is not None and state.pending_effect.status == "pending"
        else state.pending_effect
    )
    return replace(
        state,
        phase="ERROR_RECOVERY",
        last_error_code="INTERRUPTED_TRANSITION",
        pending_effect=updated_effect,
    )


def load_fsm_state(user_id: str, conversation_id: str, *, auto_recover: bool = True) -> tuple[ConversationState, int]:
    """Load FSM state and row version for `(user_id, conversation_id)`.

    Returns `(ConversationState(), 0)` when the conversation does not exist for this user.
    When `auto_recover=True` (default), interrupted in-flight transitions are converted to
    `ERROR_RECOVERY` with `pending_effect.status='unknown'` while keeping `confirmation_id`.
    """
    with db.read() as conn:
        row = conn.execute(
            "SELECT c.state, COALESCE(v.version, 0) AS version "
            "FROM conversations c "
            "LEFT JOIN conversation_versions v ON v.conversation_id = c.id "
            "WHERE c.id = ? AND c.user_id = ?",
            (conversation_id, user_id),
        ).fetchone()
    if not row:
        return ConversationState(), 0
    blob = json.loads(row["state"])
    if not isinstance(blob, dict):
        blob = {}
    fsm_state = deserialize_state(blob.get("fsm"))
    if auto_recover:
        fsm_state = recover_interrupted(fsm_state)
    return fsm_state, int(row["version"])


LEASE_SECONDS = 90.0  # longer than one MCP call and its retry may take
_SETTLED = ("completed", "continuation", "failed")


def effect_key(user_id: str, conversation_id: str, effect_id: str) -> str:
    """The idempotency key of an effect's write: always the same one for the same effect."""
    return "fsm:" + hashlib.sha256(json.dumps([user_id, conversation_id, effect_id]).encode()).hexdigest()[:48]


def _upsert_effect_in_tx(conn, user_id: str, conversation_id: str, effect: PendingEffect, now: float, owner: str | None = None) -> None:
    """Record an effect, or settle it. An event has one effect for ever; a settled one is never opened again, however
    long ago its event left the state's own list; and only its claimant may settle a claim that is still running."""
    row = conn.execute("SELECT * FROM fsm_effects WHERE conversation_id = ? AND event_id = ?", (conversation_id, effect.event_id)).fetchone()
    if row is None:
        conn.execute(
            """INSERT INTO fsm_effects (
                effect_id, event_id, conversation_id, user_id, effect_type, arguments, confirmation_id, expected_cart_version,
                status, result_summary, reconciliation_note, owner, lease_expires_at, idempotency_key, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (effect.effect_id, effect.event_id, conversation_id, user_id, effect.effect_type,
             json.dumps(effect.args_dict(), ensure_ascii=False), effect.confirmation_id, effect.expected_cart_version, effect.status,
             effect.result_summary, effect.reconciliation_note, owner, now + LEASE_SECONDS if owner else None,
             effect_key(user_id, conversation_id, effect.effect_id), now, now))
        return
    if row["effect_id"] != effect.effect_id or row["user_id"] != user_id or row["effect_type"] != effect.effect_type:
        raise DuplicateEffectEventError(conversation_id, effect.event_id)
    if row["status"] in _SETTLED:
        if effect.status != row["status"]:
            raise DuplicateEffectEventError(conversation_id, effect.event_id)
        return
    if owner is None and row["owner"] and effect.status == "pending" and row["status"] == "pending":
        return  # an unrelated save of the same state
    if row["owner"] and row["owner"] != owner and row["lease_expires_at"] and row["lease_expires_at"] > now:
        raise EffectClaimedError(conversation_id, effect.event_id)
    conn.execute("UPDATE fsm_effects SET status = ?, result_summary = ?, reconciliation_note = ?, updated_at = ?, "
                 "owner = CASE WHEN ? THEN NULL ELSE owner END WHERE conversation_id = ? AND event_id = ?",
                 (effect.status, effect.result_summary, effect.reconciliation_note, now, effect.status in _SETTLED,
                  conversation_id, effect.event_id))


def take_over(user_id: str, conversation_id: str, event_id: str, owner: str) -> bool:
    """Claim an unfinished effect whose worker is gone. False while its lease still runs. The claim allows finding out
    what became of it, not carrying it out again."""
    now = time.time()
    with db.write() as conn:
        return conn.execute(
            "UPDATE fsm_effects SET owner = ?, lease_expires_at = ?, updated_at = ? WHERE user_id = ? AND conversation_id = ? "
            "AND event_id = ? AND status IN ('pending', 'unknown') AND (owner IS NULL OR owner = ? OR lease_expires_at <= ?)",
            (owner, now + LEASE_SECONDS, now, user_id, conversation_id, event_id, owner, now)).rowcount == 1


def save_fsm_state(
    user_id: str,
    conversation_id: str,
    state: ConversationState,
    *,
    expected_version: int,
    owner: str | None = None,
    keep: dict | None = None,
) -> int:
    """Persist FSM state and any `pending_effect` atomically using optimistic concurrency.

    Preserves all legacy keys in `conversations.state` JSON and the 4-column shape of
    `conversations` (version tracking lives in `conversation_versions` maintained by triggers).
    Returns the new row version on success, or raises OptimisticConcurrencyError on conflict.
    """
    now = time.time()
    serialized = serialize_state(state)
    with db.write() as conn:
        existing = conn.execute(
            "SELECT c.user_id, c.state, COALESCE(v.version, 0) AS version "
            "FROM conversations c "
            "LEFT JOIN conversation_versions v ON v.conversation_id = c.id "
            "WHERE c.id = ?",
            (conversation_id,),
        ).fetchone()
        if existing is None:
            if expected_version != 0:
                raise OptimisticConcurrencyError(conversation_id, expected_version)
            blob = {**(keep or {}), "fsm": serialized}
            try:
                conn.execute(
                    "INSERT INTO conversations (id, user_id, state, updated_at) VALUES (?,?,?,?)",
                    (conversation_id, user_id, json.dumps(blob), now),
                )
            except sqlite3.IntegrityError:
                raise OptimisticConcurrencyError(conversation_id, expected_version) from None
            if state.pending_effect is not None:
                _upsert_effect_in_tx(conn, user_id, conversation_id, state.pending_effect, now, owner)
            row = conn.execute(
                "SELECT version FROM conversation_versions WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            return int(row["version"]) if row else 1
        if existing["user_id"] != user_id:
            # Never disclose or overwrite another user's conversation.
            raise OptimisticConcurrencyError(conversation_id, expected_version)
        if int(existing["version"]) != expected_version:
            raise OptimisticConcurrencyError(conversation_id, expected_version)
        blob = json.loads(existing["state"])
        if not isinstance(blob, dict):
            blob = {}
        blob |= {**(keep or {}), "fsm": serialized}  # `keep`: the chat's other facts, such as its restrictions
        cur = conn.execute(
            "UPDATE conversations SET state = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (json.dumps(blob), now, conversation_id, user_id),
        )
        if cur.rowcount != 1:
            raise OptimisticConcurrencyError(conversation_id, expected_version)
        if state.pending_effect is not None:
            _upsert_effect_in_tx(conn, user_id, conversation_id, state.pending_effect, now, owner)
        row = conn.execute(
            "SELECT version FROM conversation_versions WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
        return int(row["version"]) if row else expected_version + 1


def reconcile_place_order(user: dict, confirmation_id: str | None) -> dict[str, Any]:
    """Authoritatively reconcile an uncertain `place_order` effect without replaying it.

    Checks `orders` directly by `(user_id, confirmation_id)` rather than assuming a repeated
    `CONFIRMATION_ALREADY_USED` error always returns `order_id`.
    """
    if not confirmation_id:
        return {"status": "unknown", "order_id": None, "note": "Missing confirmation_id; check order history."}
    with db.read() as conn:
        order = conn.execute(
            "SELECT id, status FROM orders WHERE user_id = ? AND confirmation_id = ?",
            (user["id"], confirmation_id),
        ).fetchone()
        if order:
            return {"status": "completed", "order_id": order["id"], "order_status": order["status"]}
        conf = conn.execute(
            "SELECT used_at, expires_at FROM confirmations WHERE id = ? AND user_id = ?",
            (confirmation_id, user["id"]),
        ).fetchone()
    if conf is None:
        return {"status": "failed", "order_id": None, "note": "Confirmation not found for this user."}
    if conf["used_at"] is not None:
        return {"status": "unknown", "order_id": None, "note": "Confirmation was marked used but no order row matched; manual verification required."}
    return {"status": "not_committed", "order_id": None, "note": "Confirmation is unused; do not replay automatically without user confirmation."}


def reconcile_cart_effect(user: dict, expected_cart_version: int | None) -> dict[str, Any]:
    """Reconcile an uncertain cart mutation by reading the authoritative cart without resending the batch."""
    from ..services import cart as cart_service

    view = cart_service.view(user)
    if expected_cart_version is None:
        return {"status": "unknown", "cart": view, "note": "Missing expected_cart_version; inspect current cart."}
    if view["version"] > expected_cart_version:
        return {"status": "changed", "cart": view, "note": "Cart version advanced; batch may have committed or cart changed externally. Do not resend."}
    return {"status": "unchanged", "cart": view, "note": "Cart version is still at expected_version; batch did not commit."}


@dataclass(frozen=True)
class EffectExecutionSummary:
    succeeded: tuple[Effect, ...]
    failed_effect: Effect | None
    results: tuple[dict, ...]
    outcome: EffectOutcome = "succeeded"
    error_code: str | None = None
    error_message: str | None = None

    @property
    def ok(self) -> bool:
        return self.outcome == "succeeded" and self.failed_effect is None


async def execute_effects(
    effects: Iterable[Effect],
    handler: EffectHandler,
) -> EffectExecutionSummary:
    """Execute FSM effects sequentially through the authoritative handler.

    Safety guarantees:
    - Refuses more than one mutating `CALL_TOOL` effect per transition.
    - Requires `result.get("ok") is True` for success (missing `ok` is NEVER treated as success).
    - Classifies outcomes explicitly as `succeeded`, `continuation`, `failed`, or `unknown`.
    - Never reports timeouts, exceptions, or malformed responses as definite failures.
    """
    effect_list = list(effects)
    mutating_count = sum(1 for e in effect_list if e.kind == "CALL_TOOL" and e.tool_name in _MUTATING_TOOLS)
    if mutating_count > 1:
        return EffectExecutionSummary(
            succeeded=(),
            failed_effect=effect_list[0] if effect_list else None,
            results=(),
            outcome="failed",
            error_code="MULTIPLE_MUTATIONS_REFUSED",
            error_message="Refusing to execute more than one mutating tool effect per transition.",
        )

    succeeded: list[Effect] = []
    results: list[dict] = []
    for effect in effect_list:
        try:
            result = await handler(effect)
        except Exception as exc:
            return EffectExecutionSummary(
                succeeded=tuple(succeeded),
                failed_effect=effect,
                results=tuple(results),
                outcome="unknown",
                error_code="EFFECT_EXCEPTION",
                error_message=type(exc).__name__,
            )
        if not isinstance(result, dict):
            return EffectExecutionSummary(
                succeeded=tuple(succeeded),
                failed_effect=effect,
                results=tuple(results),
                outcome="unknown",
                error_code="INVALID_EFFECT_RESULT",
                error_message="Effect handler did not return a dict.",
            )
        results.append(result)
        ok_val = result.get("ok")
        if ok_val is not True:
            if "ok" not in result or not isinstance(ok_val, bool):
                return EffectExecutionSummary(
                    succeeded=tuple(succeeded),
                    failed_effect=effect,
                    results=tuple(results),
                    outcome="unknown",
                    error_code="MISSING_OK_FIELD",
                    error_message="Effect handler result did not include boolean ok=True.",
                )
            err = result.get("error") if isinstance(result.get("error"), dict) else {}
            code = str(err.get("code") or "EFFECT_FAILED")
            message = str(err.get("message") or "Effect execution failed.")
            if code == "RECONFIRMATION_REQUIRED":
                return EffectExecutionSummary(
                    succeeded=tuple(succeeded),
                    failed_effect=effect,
                    results=tuple(results),
                    outcome="continuation",
                    error_code=code,
                    error_message=message,
                )
            outcome: EffectOutcome = "unknown" if code in _UNKNOWN_ERROR_CODES else "failed"
            return EffectExecutionSummary(
                succeeded=tuple(succeeded),
                failed_effect=effect,
                results=tuple(results),
                outcome=outcome,
                error_code=code,
                error_message=message,
            )
        succeeded.append(effect)
    return EffectExecutionSummary(
        succeeded=tuple(succeeded),
        failed_effect=None,
        results=tuple(results),
        outcome="succeeded",
    )
