"""Stage 2 optimistic-concurrency persistence and deterministic effect execution helpers.

Design rules:
- Uses the existing SQLite `db.read()` / `db.write()` helpers and additive `conversations.version`.
- Never holds a database transaction open across model or network calls.
- Protects against concurrent updates and last-writer-wins corruption via CAS on `version`.
- Routes effects through an injected handler (canonical MCP tools in production) and halts
  immediately on first failure without introducing partial-commit cart logic.
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import asdict, dataclass, replace
from typing import Awaitable, Callable, Iterable

from .. import db
from ..errors import TwiggyError
from .fsm import ConversationState, Effect

EffectHandler = Callable[[Effect], Awaitable[dict]]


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


def serialize_state(state: ConversationState) -> dict:
    data = asdict(state)
    data["processed_event_ids"] = list(state.processed_event_ids)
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
    )


def load_fsm_state(user_id: str, conversation_id: str) -> tuple[ConversationState, int]:
    """Load FSM state and row version for `(user_id, conversation_id)`.

    Returns `(ConversationState(), 0)` when the conversation does not exist for this user.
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
    return fsm_state, int(row["version"])


def save_fsm_state(
    user_id: str,
    conversation_id: str,
    state: ConversationState,
    *,
    expected_version: int,
) -> int:
    """Persist FSM state using optimistic concurrency (`version == expected_version`).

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
            blob = {"fsm": serialized}
            try:
                conn.execute(
                    "INSERT INTO conversations (id, user_id, state, updated_at) VALUES (?,?,?,?)",
                    (conversation_id, user_id, json.dumps(blob), now),
                )
            except sqlite3.IntegrityError:
                raise OptimisticConcurrencyError(conversation_id, expected_version) from None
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
        blob["fsm"] = serialized
        cur = conn.execute(
            "UPDATE conversations SET state = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (json.dumps(blob), now, conversation_id, user_id),
        )
        if cur.rowcount != 1:
            raise OptimisticConcurrencyError(conversation_id, expected_version)
        row = conn.execute(
            "SELECT version FROM conversation_versions WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
        return int(row["version"]) if row else expected_version + 1


def recover_interrupted(state: ConversationState) -> ConversationState:
    """Fail closed after a process restart when an effectful turn was interrupted mid-flight.

    Clears any unverified pending confirmation so a subsequent 'yes' cannot confirm an
    ambiguous or interrupted operation.
    """
    if not state.in_flight_event_id:
        return state
    return replace(
        state,
        phase="ERROR_RECOVERY",
        pending_confirmation_id=None,
        pending_reconfirmation_id=None,
        pending_total=None,
        pending_cart_version=None,
        pending_expires_at=None,
        last_error_code="INTERRUPTED_TRANSITION",
        in_flight_event_id=None,
    )


@dataclass(frozen=True)
class EffectExecutionSummary:
    succeeded: tuple[Effect, ...]
    failed_effect: Effect | None
    results: tuple[dict, ...]
    error_code: str | None = None
    error_message: str | None = None

    @property
    def ok(self) -> bool:
        return self.failed_effect is None


async def execute_effects(
    effects: Iterable[Effect],
    handler: EffectHandler,
) -> EffectExecutionSummary:
    """Execute FSM effects sequentially through the authoritative handler, halting on first failure.

    Does NOT swallow exceptions as success and does NOT retry partial mutations.
    """
    succeeded: list[Effect] = []
    results: list[dict] = []
    for effect in effects:
        try:
            result = await handler(effect)
        except Exception as exc:
            return EffectExecutionSummary(
                succeeded=tuple(succeeded),
                failed_effect=effect,
                results=tuple(results),
                error_code="EFFECT_EXCEPTION",
                error_message=type(exc).__name__,
            )
        if not isinstance(result, dict):
            return EffectExecutionSummary(
                succeeded=tuple(succeeded),
                failed_effect=effect,
                results=tuple(results),
                error_code="INVALID_EFFECT_RESULT",
                error_message="Effect handler did not return a dict.",
            )
        results.append(result)
        if not result.get("ok", True):
            err = result.get("error") if isinstance(result.get("error"), dict) else {}
            return EffectExecutionSummary(
                succeeded=tuple(succeeded),
                failed_effect=effect,
                results=tuple(results),
                error_code=str(err.get("code") or "EFFECT_FAILED"),
                error_message=str(err.get("message") or "Effect execution failed."),
            )
        succeeded.append(effect)
    return EffectExecutionSummary(
        succeeded=tuple(succeeded),
        failed_effect=None,
        results=tuple(results),
    )
