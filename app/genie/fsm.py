"""Stage 2 pure deterministic conversation state machine.

Contract:
    transition(state: ConversationState, event: Event, context: TransitionContext) -> TransitionResult

Guarantees:
- Pure and deterministic: zero DB access, zero network access, zero model calls, zero clock reads.
- Does not directly execute tools or mutate carts/orders; emits explicit Effect objects for a
  separate deterministic application layer to execute through canonical MCP tool handlers.
- Never treats a model-provided `confirm_order` intent as authorization to place an order;
  existing confirmation classification, confirmation IDs, ownership checks, cart versions,
  and backend verification remain authoritative.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import re
from typing import Any, Literal

from . import cart_commands, confirm_gate, nlu
from .intent_frame import IntentFrame

MIN_STATE_CHANGING_CONFIDENCE = 0.6

ConversationPhase = Literal[
    "IDLE",
    "BROWSING",
    "EDITING_CART",
    "AWAITING_CLARIFICATION",
    "PREVIEW_PENDING",
    "AWAITING_RECONFIRMATION",
    "ORDER_COMPLETED",
    "CANCELLED",
    "ERROR_RECOVERY",
]

EventKind = Literal[
    "SEARCH_REQUESTED",
    "MENU_REQUESTED",
    "SUGGESTIONS_REQUESTED",
    "CART_EDIT_REQUESTED",
    "CART_EDIT_COMPLETED",
    "VIEW_CART_REQUESTED",
    "PREVIEW_REQUESTED",
    "PREVIEW_READY",
    "USER_CONFIRMED_EXPLICIT",
    "RECONFIRMATION_REQUIRED",
    "USER_DECLINED",
    "USER_POSTPONED",
    "SHOW_PREVIEW_REQUESTED",
    "CONSTRAINT_UPDATED",
    "QUESTION_ASKED",
    "CLARIFICATION_NEEDED",
    "ORDER_PLACED",
    "ORDER_TRACK_REQUESTED",
    "ORDER_HISTORY_REQUESTED",
    "ORDER_CANCEL_REQUESTED",
    "ORDER_CANCELLED",
    "CONFIRMATION_INVALIDATED",
    "SIDE_EFFECT_FAILED",
    "RECOVER",
]

EffectKind = Literal[
    "CALL_TOOL",
    "RESHOW_PREVIEW",
    "INVALIDATE_PREVIEW",
    "EMIT_REPLY",
    "RECORD_ERROR",
]

MAX_PROCESSED_EVENTS = 32


EffectStatus = Literal["pending", "completed", "continuation", "failed", "unknown"]


@dataclass(frozen=True)
class PendingEffect:
    effect_id: str
    event_id: str
    effect_type: str
    arguments: tuple[tuple[str, Any], ...] = ()
    confirmation_id: str | None = None
    expected_cart_version: int | None = None
    status: EffectStatus = "pending"
    result_summary: str | None = None
    reconciliation_note: str | None = None

    def args_dict(self) -> dict[str, Any]:
        return dict(self.arguments)

    @property
    def is_nonterminal(self) -> bool:
        return self.status in ("pending", "unknown")


@dataclass(frozen=True)
class ConversationState:
    phase: ConversationPhase = "IDLE"
    version: int = 0
    pending_confirmation_id: str | None = None
    pending_reconfirmation_id: str | None = None
    pending_total: int | None = None
    pending_cart_version: int | None = None
    pending_expires_at: float | None = None
    active_restaurant_id: str | None = None
    last_order_id: str | None = None
    clarification_reason: str | None = None
    clarification_kind: str | None = None
    last_error_code: str | None = None
    last_event_id: str | None = None
    processed_event_ids: tuple[str, ...] = ()
    has_unresolved_allergy: bool = False
    active_max_total: int | None = None
    standing_max_total: int | None = None
    in_flight_event_id: str | None = None
    pending_effect: PendingEffect | None = None


@dataclass(frozen=True)
class Event:
    event_id: str
    kind: EventKind
    payload: tuple[tuple[str, Any], ...] = ()

    def get(self, key: str, default: Any = None) -> Any:
        for k, v in self.payload:
            if k == key:
                return v
        return default

    def as_dict(self) -> dict[str, Any]:
        return dict(self.payload)


def make_event(event_id: str, kind: EventKind, **payload: Any) -> Event:
    return Event(event_id=event_id, kind=kind, payload=tuple(sorted(payload.items())))


@dataclass(frozen=True)
class TransitionContext:
    """Read-only facts injected into the pure transition function."""

    now: float
    has_cart_items: bool = False
    cart_version: int = 0
    explicit_confirmation_verified: bool = False
    confirmation_id_reused: bool = False
    contains_quoted_text: bool = False
    is_weak_acknowledgement: bool = False
    asked_elsewhere: bool = False
    has_tighter_constraint: bool = False
    confirmation_ttl_seconds: int = 600


@dataclass(frozen=True)
class Effect:
    kind: EffectKind
    tool_name: str | None = None
    arguments: tuple[tuple[str, Any], ...] = ()
    reply_kind: str | None = None
    reason: str | None = None

    def args_dict(self) -> dict[str, Any]:
        return dict(self.arguments)


def _tool_effect(tool_name: str, **arguments: Any) -> Effect:
    return Effect(kind="CALL_TOOL", tool_name=tool_name, arguments=tuple(sorted(arguments.items())))


def _reply_effect(reply_kind: str, reason: str | None = None) -> Effect:
    return Effect(kind="EMIT_REPLY", reply_kind=reply_kind, reason=reason)


@dataclass(frozen=True)
class TransitionResult:
    state: ConversationState
    effects: tuple[Effect, ...]
    accepted: bool
    rejection_code: str | None = None
    rejection_reason: str | None = None


def _clear_pending(state: ConversationState) -> ConversationState:
    return replace(
        state,
        pending_confirmation_id=None,
        pending_reconfirmation_id=None,
        pending_total=None,
        pending_cart_version=None,
        pending_expires_at=None,
    )


def _record_event(state: ConversationState, event_id: str) -> ConversationState:
    updated = (*state.processed_event_ids, event_id)[-MAX_PROCESSED_EVENTS:]
    return replace(state, version=state.version + 1, last_event_id=event_id, processed_event_ids=updated)


def _reject(state: ConversationState, code: str, reason: str, effects: tuple[Effect, ...] = ()) -> TransitionResult:
    return TransitionResult(
        state=state,
        effects=effects,
        accepted=False,
        rejection_code=code,
        rejection_reason=reason,
    )


def _accept(state: ConversationState, event_id: str, effects: tuple[Effect, ...] = ()) -> TransitionResult:
    return TransitionResult(
        state=_record_event(state, event_id),
        effects=effects,
        accepted=True,
    )


def transition(
    state: ConversationState,
    event: Event,
    context: TransitionContext,
) -> TransitionResult:
    """Pure state-machine transition function. Performs zero I/O or mutation."""
    if not event.event_id:
        return _reject(state, "INVALID_EVENT_ID", "event_id is required.")

    if event.event_id in state.processed_event_ids:
        return _reject(state, "DUPLICATE_EVENT", f"Event '{event.event_id}' was already processed.")

    phase = state.phase
    kind = event.kind

    # Always allow recovery from ERROR_RECOVERY (clears pending effect only when explicitly reconciled/reset).
    if kind == "RECOVER":
        if phase != "ERROR_RECOVERY":
            return _reject(state, "INVALID_TRANSITION", f"Cannot recover from phase {phase}.")
        if state.pending_effect and state.pending_effect.is_nonterminal and not event.get("reconciled", False):
            return _reject(
                state,
                "EFFECT_UNRESOLVED",
                "Cannot recover until the unresolved pending effect has been reconciled.",
                (_reply_effect("unknown_outcome", reason="reconciliation_required"),),
            )
        next_phase: ConversationPhase = "BROWSING" if context.has_cart_items else "IDLE"
        return _accept(
            replace(
                _clear_pending(state),
                phase=next_phase,
                last_error_code=None,
                in_flight_event_id=None,
                pending_effect=None,
            ),
            event.event_id,
            (_reply_effect("recovered"),),
        )

    # Always allow recording side-effect failure safely.
    if kind == "SIDE_EFFECT_FAILED":
        error_code = str(event.get("error_code") or "SIDE_EFFECT_ERROR")
        is_unknown = bool(event.get("unknown_outcome", False))
        keep_preview = (
            is_unknown
            or (
                bool(event.get("keep_existing_preview", False))
                and phase in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION")
            )
        )
        base = state if keep_preview else _clear_pending(state)
        next_effect = state.pending_effect
        if next_effect is not None:
            next_effect = replace(
                next_effect,
                status="unknown" if is_unknown else "failed",
                result_summary=error_code,
            )
        reply_kind = "unknown_outcome" if is_unknown else "recoverable_failure"
        return _accept(
            replace(
                base,
                phase="ERROR_RECOVERY",
                last_error_code=error_code,
                in_flight_event_id=None if not is_unknown else state.in_flight_event_id,
                pending_effect=next_effect,
            ),
            event.event_id,
            (
                Effect(kind="RECORD_ERROR", reason=error_code),
                _reply_effect(reply_kind, reason=error_code),
            ),
        )

    # Reject conflicting state-changing events while a nonterminal effect is unresolved (P1-9).
    _conflict_blocked = (
        "USER_CONFIRMED_EXPLICIT",
        "CART_EDIT_REQUESTED",
        "ORDER_CANCEL_REQUESTED",
        "PREVIEW_REQUESTED",
        "USER_DECLINED",
    )
    if (
        (state.in_flight_event_id is not None or (state.pending_effect and state.pending_effect.is_nonterminal))
        and kind in _conflict_blocked
    ):
        return _reject(
            state,
            "EFFECT_IN_FLIGHT",
            "Another state-changing operation is pending or unresolved; wait for reconciliation.",
            (_reply_effect("unknown_outcome", reason="effect_in_flight"),),
        )

    # Block food mutations while an allergy mention remains unresolved.
    if state.has_unresolved_allergy and kind in ("CART_EDIT_REQUESTED", "PREVIEW_REQUESTED", "USER_CONFIRMED_EXPLICIT"):
        return _reject(
            state,
            "UNRESOLVED_ALLERGY",
            "Allergy must be clarified before editing the cart or ordering.",
            (_reply_effect("clarification_request", reason="unresolved_allergy"),),
        )

    # Tighter constraints always invalidate a pending preview immediately.
    if kind == "CONSTRAINT_UPDATED":
        tighter = bool(event.get("tightens_constraints", False)) or context.has_tighter_constraint
        lift_limit = bool(event.get("lift_limit", False))
        changes_limit = bool(event.get("changes_limit", False))
        is_standing = bool(event.get("is_standing_ceiling", False))
        this_order_only = bool(event.get("this_order_only", False))
        new_max = event.get("max_total")
        unresolved = event.get("has_unresolved_allergy")
        next_max = state.active_max_total
        next_standing = state.standing_max_total
        if lift_limit:
            next_max = None  # "remove the limit for this order": the rule for every order comes back after it
            next_standing = next_standing if this_order_only else None
        elif isinstance(new_max, int) and not isinstance(new_max, bool) and new_max >= 0:
            if this_order_only:
                # Apply to the current order only; standing ceiling survives ORDER_PLACED.
                if next_standing is not None and not changes_limit:
                    next_max = min(next_standing, new_max)
                else:
                    next_max = new_max
            elif is_standing:
                if next_standing is None or changes_limit:
                    next_standing = new_max
                else:
                    next_standing = min(next_standing, new_max)
                next_max = next_standing if (next_max is None or changes_limit) else min(next_max, next_standing)
            else:
                if next_max is None or changes_limit:
                    next_max = new_max
                else:
                    next_max = min(next_max, new_max)
        updated = replace(
            state,
            has_unresolved_allergy=state.has_unresolved_allergy if unresolved is None else bool(unresolved),
            active_max_total=next_max,
            standing_max_total=next_standing,
        )
        effects: list[Effect] = []
        if phase in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION") and tighter:
            updated = replace(_clear_pending(updated), phase="EDITING_CART" if context.has_cart_items else "IDLE")
            effects.append(Effect(kind="INVALIDATE_PREVIEW", reason="constraint_updated"))
        effects.append(_reply_effect("constraint_noted"))
        return _accept(updated, event.event_id, tuple(effects))

    # Pending preview / reconfirmation invalidated externally (expiry, cart mutation, profile change).
    if kind == "CONFIRMATION_INVALIDATED":
        if phase not in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION"):
            return _reject(state, "INVALID_TRANSITION", f"No pending confirmation to invalidate in phase {phase}.")
        reason = str(event.get("reason") or "invalidated")
        return _accept(
            replace(_clear_pending(state), phase="IDLE"),
            event.event_id,
            (
                Effect(kind="INVALIDATE_PREVIEW", reason=reason),
                _reply_effect("confirmation_invalidated", reason=reason),
            ),
        )

    # Explicit confirmation gate — defense-in-depth in pure code.
    if kind == "USER_CONFIRMED_EXPLICIT":
        if phase not in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION"):
            return _reject(
                state,
                "NO_PENDING_PREVIEW",
                f"Confirmation rejected: no preview is pending in phase {phase}.",
                (_reply_effect("no_pending_preview"),),
            )
        if not state.pending_confirmation_id:
            return _reject(state, "MISSING_CONFIRMATION_ID", "Pending confirmation id is missing.")
        if phase == "AWAITING_RECONFIRMATION" and not state.pending_reconfirmation_id:
            return _reject(state, "MISSING_RECONFIRMATION_ID", "Pending reconfirmation id is missing.")
        if context.has_tighter_constraint:
            invalidated = replace(_clear_pending(state), phase="IDLE")
            return TransitionResult(
                state=_record_event(invalidated, event.event_id),
                effects=(
                    Effect(kind="INVALIDATE_PREVIEW", reason="constraint_updated"),
                    _reply_effect("preview_invalidated_constraint"),
                ),
                accepted=False,
                rejection_code="CONSTRAINT_CHANGED",
                rejection_reason="New constraint or budget limit invalidated the pending preview.",
            )
        if context.contains_quoted_text:
            return _reject(
                state,
                "QUOTED_CONFIRMATION",
                "Quoted text cannot confirm an order.",
                (_reply_effect("confirmation_request", reason="quoted_text"),),
            )
        if context.is_weak_acknowledgement:
            return _reject(
                state,
                "WEAK_ACKNOWLEDGEMENT",
                "Weak acknowledgement cannot confirm an order.",
                (_reply_effect("confirmation_request", reason="weak_ack"),),
            )
        if context.asked_elsewhere:
            return _reject(
                state,
                "UNVERIFIED_CONFIRMATION",
                "Bare confirmation after an unrelated question cannot place an order.",
                (_reply_effect("confirmation_request", reason="bare_yes_to_something_else"),),
            )
        if not context.explicit_confirmation_verified:
            return _reject(
                state,
                "UNVERIFIED_CONFIRMATION",
                "Model intent alone is not sufficient authorization to place an order.",
                (_reply_effect("confirmation_request", reason="unverified"),),
            )
        ev_conf_id = event.get("confirmation_id")
        if not ev_conf_id or str(ev_conf_id) != state.pending_confirmation_id:
            return _reject(
                state,
                "CONFIRMATION_ID_MISMATCH",
                "Confirmation event must be bound to the exact pending confirmation_id shown to the user.",
                (_reply_effect("confirmation_request", reason="confirmation_id_mismatch"),),
            )
        if phase == "AWAITING_RECONFIRMATION":
            ev_reconf_id = event.get("reconfirmation_id")
            if ev_reconf_id is not None and str(ev_reconf_id) != state.pending_reconfirmation_id:
                return _reject(
                    state,
                    "CONFIRMATION_ID_MISMATCH",
                    "Reconfirmation event does not match pending reconfirmation_id.",
                    (_reply_effect("confirmation_request", reason="reconfirmation_id_mismatch"),),
                )
        if context.confirmation_id_reused:
            invalidated = replace(_clear_pending(state), phase="IDLE")
            return TransitionResult(
                state=_record_event(invalidated, event.event_id),
                effects=(
                    Effect(kind="INVALIDATE_PREVIEW", reason="confirmation_reused"),
                    _reply_effect("confirmation_reused"),
                ),
                accepted=False,
                rejection_code="CONFIRMATION_REUSED",
                rejection_reason="Confirmation ID was already used.",
            )
        if state.pending_expires_at is not None and context.now >= state.pending_expires_at:
            invalidated = replace(_clear_pending(state), phase="IDLE")
            return TransitionResult(
                state=_record_event(invalidated, event.event_id),
                effects=(
                    Effect(kind="INVALIDATE_PREVIEW", reason="confirmation_expired"),
                    _reply_effect("confirmation_expired"),
                ),
                accepted=False,
                rejection_code="CONFIRMATION_EXPIRED",
                rejection_reason="Confirmation ID has expired.",
            )
        if state.pending_cart_version is not None and state.pending_cart_version != context.cart_version:
            invalidated = replace(_clear_pending(state), phase="IDLE")
            return TransitionResult(
                state=_record_event(invalidated, event.event_id),
                effects=(
                    Effect(kind="INVALIDATE_PREVIEW", reason="cart_version_changed"),
                    _reply_effect("cart_changed"),
                ),
                accepted=False,
                rejection_code="CART_CHANGED",
                rejection_reason="Cart changed since the preview was issued.",
            )

        args: dict[str, Any] = {"confirmation_id": state.pending_confirmation_id}
        if state.pending_reconfirmation_id:
            args["reconfirmation_id"] = state.pending_reconfirmation_id
        pending_eff = PendingEffect(
            effect_id=f"eff_{event.event_id}",
            event_id=event.event_id,
            effect_type="place_order",
            arguments=tuple(sorted(args.items())),
            confirmation_id=state.pending_confirmation_id,
            expected_cart_version=state.pending_cart_version,
            status="pending",
        )
        return _accept(
            replace(state, in_flight_event_id=event.event_id, pending_effect=pending_eff),
            event.event_id,
            (_tool_effect("place_order", **args),),
        )

    if kind == "RECONFIRMATION_REQUIRED":
        if phase not in ("PREVIEW_PENDING", "ERROR_RECOVERY") or not state.pending_confirmation_id:
            return _reject(state, "INVALID_TRANSITION", f"Cannot require reconfirmation in phase {phase}.")
        reconf_id = event.get("reconfirmation_id")
        if not reconf_id:
            return _reject(state, "MISSING_RECONFIRMATION_ID", "reconfirmation_id is required.")
        settled_eff = (
            replace(state.pending_effect, status="continuation", result_summary="RECONFIRMATION_REQUIRED")
            if state.pending_effect
            else None
        )
        return _accept(
            replace(
                state,
                phase="AWAITING_RECONFIRMATION",
                pending_reconfirmation_id=str(reconf_id),
                in_flight_event_id=None,
                pending_effect=settled_eff,
            ),
            event.event_id,
            (_reply_effect("confirmation_request", reason="reconfirmation_required"),),
        )

    if kind == "ORDER_PLACED":
        if phase not in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION", "ERROR_RECOVERY"):
            return _reject(state, "INVALID_TRANSITION", f"Cannot complete order in phase {phase}.")
        order_id = event.get("order_id")
        if not order_id:
            return _reject(state, "MISSING_ORDER_ID", "order_id is required from authoritative backend.")
        completed_eff = (
            replace(state.pending_effect, status="completed", result_summary=f"order:{order_id}")
            if state.pending_effect
            else None
        )
        return _accept(
            replace(
                _clear_pending(state),
                phase="ORDER_COMPLETED",
                last_order_id=str(order_id),
                active_max_total=state.standing_max_total,
                clarification_reason=None,
                clarification_kind=None,
                in_flight_event_id=None,
                pending_effect=completed_eff,
            ),
            event.event_id,
            (_reply_effect("order_placed"),),
        )

    if kind == "USER_DECLINED":
        if phase not in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION", "AWAITING_CLARIFICATION"):
            return _reject(state, "INVALID_TRANSITION", f"Nothing pending to decline in phase {phase}.")
        return _accept(
            replace(_clear_pending(state), phase="CANCELLED", clarification_reason=None, clarification_kind=None),
            event.event_id,
            (
                Effect(kind="INVALIDATE_PREVIEW", reason="user_declined"),
                _reply_effect("order_declined"),
            ),
        )

    if kind == "USER_POSTPONED":
        if phase not in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION"):
            return _reject(state, "INVALID_TRANSITION", f"No preview to hold in phase {phase}.")
        return _accept(state, event.event_id, (_reply_effect("order_postponed"),))

    if kind == "SHOW_PREVIEW_REQUESTED":
        if phase in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION"):
            expired = state.pending_expires_at is not None and context.now >= state.pending_expires_at
            stale_cart = state.pending_cart_version is not None and state.pending_cart_version != context.cart_version
            if not context.has_cart_items:
                invalidated = replace(_clear_pending(state), phase="IDLE")
                return TransitionResult(
                    state=_record_event(invalidated, event.event_id),
                    effects=(
                        Effect(kind="INVALIDATE_PREVIEW", reason="empty_cart"),
                        _reply_effect("clarification_request", reason="empty_cart"),
                    ),
                    accepted=False,
                    rejection_code="EMPTY_CART",
                    rejection_reason="Cannot show order preview for an empty cart.",
                )
            if not expired and not stale_cart:
                return _accept(state, event.event_id, (Effect(kind="RESHOW_PREVIEW"),))
            reason = "confirmation_expired" if expired else "cart_version_changed"
            return _accept(
                replace(_clear_pending(state), phase="EDITING_CART"),
                event.event_id,
                (
                    Effect(kind="INVALIDATE_PREVIEW", reason=reason),
                    _tool_effect("preview_order"),
                ),
            )
        if not context.has_cart_items:
            return _reject(
                state,
                "EMPTY_CART",
                "Cannot show order preview for an empty cart.",
                (_reply_effect("clarification_request", reason="empty_cart"),),
            )
        return _accept(state, event.event_id, (_tool_effect("preview_order"),))

    if kind == "SEARCH_REQUESTED":
        return _accept(
            replace(state, phase="BROWSING", clarification_reason=None, clarification_kind=None),
            event.event_id,
            (_tool_effect("search_restaurants", **event.as_dict()),),
        )

    if kind == "MENU_REQUESTED":
        restaurant_id = event.get("restaurant_id")
        return _accept(
            replace(
                state,
                phase="BROWSING",
                active_restaurant_id=str(restaurant_id) if restaurant_id else state.active_restaurant_id,
                clarification_reason=None,
                clarification_kind=None,
            ),
            event.event_id,
            (_tool_effect("get_menu", **event.as_dict()),),
        )

    if kind == "SUGGESTIONS_REQUESTED":
        return _accept(
            replace(state, phase="BROWSING", clarification_reason=None, clarification_kind=None),
            event.event_id,
            (_tool_effect("get_suggestions", **event.as_dict()),),
        )

    if kind == "VIEW_CART_REQUESTED":
        # Viewing the cart preserves any pending preview.
        return _accept(state, event.event_id, (_tool_effect("view_cart"),))

    if kind == "CART_EDIT_REQUESTED":
        # Any cart edit invalidates an existing preview deterministically.
        # Multi-operation atomicity is delegated to the authoritative cart handler (not split here).
        had_preview = phase in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION")
        cart_args = event.as_dict()
        expected_cv = cart_args.get("expected_version")
        if not isinstance(expected_cv, int) or isinstance(expected_cv, bool):
            expected_cv = context.cart_version
        pending_eff = PendingEffect(
            effect_id=f"eff_{event.event_id}",
            event_id=event.event_id,
            effect_type="apply_cart_changes",
            arguments=tuple(sorted(cart_args.items())),
            expected_cart_version=expected_cv,
            status="pending",
        )
        next_state = replace(
            _clear_pending(state),
            phase="EDITING_CART",
            clarification_reason=None,
            clarification_kind=None,
            in_flight_event_id=event.event_id,
            pending_effect=pending_eff,
        )
        effects_list: list[Effect] = []
        if had_preview:
            effects_list.append(Effect(kind="INVALIDATE_PREVIEW", reason="cart_edit_requested"))
        effects_list.append(_tool_effect("apply_cart_changes", **cart_args))
        return _accept(next_state, event.event_id, tuple(effects_list))

    if kind == "PREVIEW_REQUESTED":
        if not context.has_cart_items:
            return _reject(
                state,
                "EMPTY_CART",
                "Cannot preview an empty cart.",
                (_reply_effect("clarification_request", reason="empty_cart"),),
            )
        return _accept(
            replace(state, phase="EDITING_CART"),
            event.event_id,
            (_tool_effect("preview_order", **event.as_dict()),),
        )

    if kind == "CART_EDIT_COMPLETED":
        if not state.pending_effect or state.pending_effect.effect_type not in ("change_cart", "apply_cart_changes"):
            return _reject(state, "INVALID_TRANSITION", "No pending cart edit to complete.")
        settled_eff = replace(state.pending_effect, status="completed", result_summary="cart_updated")
        next_phase: ConversationPhase = (
            ("EDITING_CART" if context.has_cart_items else "IDLE")
            if phase == "ERROR_RECOVERY"
            else phase
        )
        next_err = None if phase == "ERROR_RECOVERY" else state.last_error_code
        return _accept(
            replace(
                state,
                phase=next_phase,
                last_error_code=next_err,
                in_flight_event_id=None,
                pending_effect=settled_eff,
            ),
            event.event_id,
            (),
        )

    if kind == "PREVIEW_READY":
        if state.pending_effect and state.pending_effect.is_nonterminal:
            return _reject(
                state,
                "EFFECT_IN_FLIGHT",
                "Cannot accept a new preview while a previous effect is unresolved.",
                (_reply_effect("unknown_outcome", reason="effect_in_flight"),),
            )
        confirmation_id = event.get("confirmation_id")
        total = event.get("total")
        cart_version = event.get("cart_version")
        if not confirmation_id or total is None or cart_version is None:
            return _reject(state, "INVALID_PREVIEW_PAYLOAD", "confirmation_id, total, and cart_version are required.")
        ttl = int(event.get("expires_in_seconds") or context.confirmation_ttl_seconds)
        return _accept(
            replace(
                state,
                phase="PREVIEW_PENDING",
                pending_confirmation_id=str(confirmation_id),
                pending_reconfirmation_id=None,
                pending_total=int(total),
                pending_cart_version=int(cart_version),
                pending_expires_at=context.now + ttl,
                active_restaurant_id=str(event.get("restaurant_id")) if event.get("restaurant_id") else state.active_restaurant_id,
                clarification_reason=None,
                clarification_kind=None,
                in_flight_event_id=None,
            ),
            event.event_id,
            (_reply_effect("preview_summary"),),
        )

    if kind == "QUESTION_ASKED":
        # Read-only questions leave pending preview untouched.
        return _accept(state, event.event_id, (_reply_effect("answer_question"),))

    if kind == "CLARIFICATION_NEEDED":
        reason = str(event.get("reason") or "needs_clarification")
        kind_tag = str(event.get("clarification_kind") or "ambiguous")
        # Preserve pending preview or completed order state on clarification remarks.
        next_phase = (
            phase
            if phase in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION", "ORDER_COMPLETED")
            else "AWAITING_CLARIFICATION"
        )
        return _accept(
            replace(state, phase=next_phase, clarification_reason=reason, clarification_kind=kind_tag),
            event.event_id,
            (_reply_effect("clarification_request", reason=reason),),
        )

    if kind == "ORDER_TRACK_REQUESTED":
        order_id = event.get("order_id") or state.last_order_id
        if not order_id:
            return _reject(
                state,
                "MISSING_ORDER_ID",
                "No order ID was provided or remembered.",
                (_reply_effect("clarification_request", reason="missing_order_id"),),
            )
        return _accept(state, event.event_id, (_tool_effect("track_order", order_id=str(order_id)),))

    if kind == "ORDER_HISTORY_REQUESTED":
        limit = event.get("limit")
        args_hist: dict[str, Any] = {}
        if isinstance(limit, int) and not isinstance(limit, bool) and 1 <= limit <= 20:
            args_hist["limit"] = limit
        return _accept(state, event.event_id, (_tool_effect("get_order_history", **args_hist),))

    if kind == "ORDER_CANCEL_REQUESTED":
        # If a preview is waiting and no placed order id is specified, decline the preview instead.
        if phase in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION") and not event.get("order_id"):
            return _accept(
                replace(_clear_pending(state), phase="CANCELLED"),
                event.event_id,
                (
                    Effect(kind="INVALIDATE_PREVIEW", reason="user_cancelled_preview"),
                    _reply_effect("order_declined"),
                ),
            )
        order_id = event.get("order_id") or state.last_order_id
        if not order_id:
            return _reject(
                state,
                "MISSING_ORDER_ID",
                "No order ID was provided to cancel.",
                (_reply_effect("clarification_request", reason="missing_order_id"),),
            )
        args = {"order_id": str(order_id)}
        if event.get("reason"):
            args["reason"] = str(event.get("reason"))
        pending_eff = PendingEffect(
            effect_id=f"eff_{event.event_id}",
            event_id=event.event_id,
            effect_type="cancel_order",
            arguments=tuple(sorted(args.items())),
            status="pending",
        )
        return _accept(
            replace(state, in_flight_event_id=event.event_id, pending_effect=pending_eff),
            event.event_id,
            (_tool_effect("cancel_order", **args),),
        )

    if kind == "ORDER_CANCELLED":
        completed_eff = (
            replace(state.pending_effect, status="completed", result_summary="cancelled")
            if state.pending_effect
            else None
        )
        return _accept(
            replace(_clear_pending(state), phase="CANCELLED", in_flight_event_id=None, pending_effect=completed_eff),
            event.event_id,
            (_reply_effect("order_cancelled"),),
        )

    return _reject(state, "UNSUPPORTED_EVENT", f"Unsupported event kind '{kind}'.")


_ACTION_NEGATION = re.compile(
    r"\b(?:do not|don't|dont|not|never|no way|nope|refuse|won't|wouldn't|can't|cannot|"
    r"mat|nahi|nahin|nhi|na karein|na karo|bilkul nahi)\b"
)
_HYPOTHETICAL_START = re.compile(
    r"^(?:what if|what happens? if|suppose|imagine|if i|if we|agar|maan lo|kya hoga)\b"
)
_HYPOTHETICAL_ANY = re.compile(r"\b(?:what if|what happens? if|suppose|imagine|maan lo)\b")
_UNCERTAINTY_WORDS = re.compile(r"\b(?:maybe|might|not sure|unsure|probably|perhaps|possibly|i think|shayad|pakka nahi|pata nahi)\b")
_TAKES_AWAY = re.compile(r"\b(?:remove|lift|drop|hata\w*|nikal\w*)\b")
_NEGATED_POSTPONE = re.compile(
    r"\b(?:do not|don'?t|dont|not|mat|nahi)\s+(?:wait|hold|postpone|delay|ruk\w*)\b|"
    r"\b(?:place|order|confirm)\s+(?:it\s+)?now\b"
)
_STATE_CHANGING_INTENTS = frozenset({
    "confirm_order",
    "decline_order",
    "postpone_order",
    "cart_edit",
    "cancel_order",
})


def _safe_nlu_parse(text: str) -> nlu.Parsed | None:
    """Parse with authoritative NLU utilities when menu tables are available."""
    try:
        return nlu.parse(text)
    except Exception:
        return None


def _is_hypothetical_or_question(raw_message: str) -> bool:
    if re.search(r"[?\uff1f\u061f]", raw_message):
        return True
    norm = nlu.normalise(raw_message)
    return bool(_HYPOTHETICAL_START.search(norm) or _HYPOTHETICAL_ANY.search(norm))


def _has_quote_or_report(raw_message: str) -> bool:
    return bool(
        nlu._QUOTED.search(raw_message.lower())
        or nlu._QUOTATION.search(raw_message)
        or nlu._REPORT_CUE.search(raw_message)
        or nlu.only_others_ask(raw_message)
    )


def _amount_in_text(amount: int | None, text: str) -> bool:
    if amount is None or isinstance(amount, bool):
        return False
    norm = nlu._digits(nlu.normalise(text))
    return bool(re.search(rf"(?<!\d){amount}(?!\d)", norm))


def _corroborates_cancel(raw_message: str, own: str) -> bool:
    """The live path's own rule: one whole sentence that is an instruction to cancel."""
    return bool(own.strip()) and not _has_quote_or_report(raw_message) and nlu.wants_cancel(own)


def instructs_clear(raw_message: str, own: str) -> bool:
    if _has_quote_or_report(raw_message) or not own.strip():
        return False
    command = cart_commands.parse(re.sub(r"\bkhaali\b", "khali", nlu.normalise(own)))
    return command is not None and command.kind == "clear"


def _corroborates_cart_edit(raw_message: str, own: str, operations: list) -> bool:
    if _has_quote_or_report(raw_message) or not own.strip():
        return False
    if any(op.action == "clear" for op in operations):
        return len(operations) == 1 and instructs_clear(raw_message, own)
    return nlu.instructs_edit(raw_message) and _words_support(own, operations)


def _words_support(own: str, operations: list) -> bool:
    """Every dish named and every number given in the operations is in the user's own words. A model may leave something
    out, which is then asked about; it may not put anything in."""
    parsed = _safe_nlu_parse(own)
    if parsed is None:
        return False
    words = cart_commands._words(nlu.normalise(own))
    numbers = {int(n) for n in re.findall(r"\b\d{1,2}\b", parsed.text)} | {
        n for w, n in nlu.NUMBER_WORDS.items() if re.search(rf"\b{w}\b", parsed.text)} | set(parsed.quantities.values())
    if parsed.quantity:
        numbers.add(parsed.quantity)
    if re.search(r"\b(?:do|couple|both|dono)\b", parsed.text):
        numbers.add(2)
    for op in operations:
        for name in (op.item_name, op.replacement_item_name):
            if name and not cart_commands._words(nlu.normalise(name)) <= words:
                return False
        if (op.dish_id and not op.item_name) or (op.replacement_dish_id and not op.replacement_item_name):
            return False  # an id the user cannot have said, with no name to hold against their words
        amount = op.quantity if op.quantity is not None else abs(op.relative_delta) if op.relative_delta is not None else None
        if amount is not None and amount != 0 and amount not in numbers and not (amount == 1 and op.action in ("add", "remove")):
            return False
    return True


def _corroborates_lift_limit(raw_message: str, own: str) -> bool:
    if _has_quote_or_report(raw_message) or _is_hypothetical_or_question(raw_message) or not own.strip():
        return False
    norm_own = nlu.normalise(own)
    if _ACTION_NEGATION.search(norm_own):
        return False
    if nlu._LIFT_LIMIT.search(norm_own) and nlu._plain_statement(own, norm_own):
        return True
    parsed = _safe_nlu_parse(own)
    return bool(parsed and parsed.lift_limit)


def _keeps_things_as_they_are(message: str) -> bool:
    """"Don't remove my limit": told not to do something, and nothing else."""
    text = nlu.normalise(nlu.own_words(message))
    if not (_ACTION_NEGATION.search(text) and _TAKES_AWAY.search(text)):
        return False
    parsed = _safe_nlu_parse(message)
    return not (parsed and parsed.dishes)


def event_from_intent_frame(frame: IntentFrame, **kw: Any) -> tuple[Event, dict[str, Any]]:
    """See _event_from_intent_frame. One rule on top: an edit asked for while a preview waits, but not understood well
    enough to make, still withdraws that preview. "Yes, and make it three" may never end in the old order."""
    event, flags = _event_from_intent_frame(frame, **kw)
    message = kw["raw_message"]
    if (event.kind == "CLARIFICATION_NEEDED" and kw["current_phase"] in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION")
            and not flags["contains_quoted_text"] and not _is_hypothetical_or_question(message)
            and not _keeps_things_as_they_are(message)
            and (nlu.instructs_edit(message) or event.get("reason") == "confirmation_with_change")):
        return make_event(event.event_id, "CONFIRMATION_INVALIDATED", reason="change_requested"), flags
    return event, flags


def _event_from_intent_frame(
    frame: IntentFrame,
    *,
    event_id: str,
    raw_message: str,
    current_phase: ConversationPhase,
    pending_items: list[tuple[str, int]] | None = None,
    pending_confirmation_id: str | None = None,
    shown_confirmation_id: str | None = None,
    asked_elsewhere: bool = False,
    classifier_label: str | None = None,
) -> tuple[Event, dict[str, Any]]:
    """Explicit adapter from a validated IntentFrame (Stage 1) to an FSM Event + context flags.

    Security contract:
    - Never trusts model labels (`intent`, `is_negated`, `contains_quoted_text`) alone for any
      state-changing action; requires deterministic corroboration from `app.genie.nlu`.
    - Always prioritizes new/tighter dietary, allergy, or budget restrictions BEFORE clarification
      or confirmation branches.
    - Delegates confirmation eligibility to the shared `app.genie.confirm_gate` helper. A confirmation event carries
      `shown_confirmation_id`: the id of the preview that was actually on the user's screen, from the record of what was
      shown. It is never copied from the pending id it is then compared with; without it nothing can be confirmed.
    """
    own = nlu.own_words(raw_message)
    norm_own = nlu.normalise(own) if own else ""
    statements = nlu.statements_only(raw_message)
    is_pure_ingredient_q = not statements.strip() and nlu.is_ingredient_question(raw_message)
    parsed_own = _safe_nlu_parse(own) if own.strip() else None

    is_weak_ack = nlu.is_acknowledgement(raw_message)
    is_question = _is_hypothetical_or_question(raw_message)
    quoted = bool(frame.contains_quoted_text or _has_quote_or_report(raw_message))

    # --- Safety & dietary restrictions (NEVER dropped by needs_clarification) ---
    model_tight_diet = []
    if not is_pure_ingredient_q:
        for s in frame.dietary_statements:
            if s.kind in ("allergy", "diet_restriction", "adverse_reaction") and not s.is_negated:
                # An ingredient question phrased about a dish must not become an allergy declaration.
                if nlu.is_ingredient_question(raw_message) and not (
                    parsed_own and (parsed_own.allergies or parsed_own.allergens or parsed_own.diet or parsed_own.adverse)
                ):
                    continue
                model_tight_diet.append(s)

    nlu_has_diet = bool(
        parsed_own and (parsed_own.allergies or parsed_own.allergens or parsed_own.diet or parsed_own.adverse)
    )
    has_tighter_diet = bool(model_tight_diet) or nlu_has_diet

    # An allergy only the model heard is not stored as one and not ignored either: food waits until the user names it.
    only_the_model_heard = [s for s in model_tight_diet if s.kind == "allergy" and not (
        parsed_own and any(a.replace("_", " ") in s.value.lower().replace("_", " ") or s.value.lower().replace("_", " ") in a.replace("_", " ")
                           for a in (*parsed_own.allergens, *parsed_own.allergies)))]
    has_unresolved_allergy = bool(
        (parsed_own and parsed_own.unresolved_allergy)
        or only_the_model_heard
        or (
            not is_pure_ingredient_q
            and any(s.kind in ("allergy", "adverse_reaction") and not s.is_negated and s.is_uncertain for s in model_tight_diet)
        )
    )

    # Only the user's own bare "no allergy" (or a complete list) clears it; "my brother has no allergies" does not.
    clears_allergy = bool(not quoted and not is_question and not _UNCERTAINTY_WORDS.search(norm_own)
                          and parsed_own and nlu.clears_unread_allergy(parsed_own))

    # --- Budget constraints (deterministic corroboration + negation safety) ---
    budget_payload: dict[str, Any] = {}
    has_tighter_budget = False
    budget_clarification: str | None = None

    b = frame.budget
    # First trust deterministic parser for limits in the user's own words (handles "don't go above 200" even if model sets is_negated=True!).
    # The number is always the one the user said about their own limit. A model's number never sets one: "my friend's bill
    # was 900" and "I won't pay 900" hold a figure and no limit.
    keeps_the_limit = bool(_ACTION_NEGATION.search(norm_own) and _TAKES_AWAY.search(norm_own))  # "300 ki limit mat hatao"
    if parsed_own and parsed_own.max_total is not None and not quoted and not keeps_the_limit:
        one_off, standing = bool(parsed_own.this_order_only), bool(parsed_own.ceiling)
        budget_payload = {"max_total": parsed_own.max_total}
        if parsed_own.changes_limit and not parsed_own.negated_limit and not is_question and not frame.is_negated and not (b and b.is_negated):
            budget_payload |= {"budget_kind": "change_limit", "changes_limit": True, "is_standing_ceiling": standing or not one_off}
        else:  # without a plain "raise it", a figure can only narrow what is already held
            budget_payload["budget_kind"] = "this_order_only" if one_off else "set_ceiling" if standing else "set_limit"
            if standing and not one_off:
                budget_payload["is_standing_ceiling"] = True
        if one_off:
            budget_payload["this_order_only"] = True
        has_tighter_budget = True
    elif b and b.kind == "change_limit":
        budget_clarification = "uncorroborated_or_negated_change_limit"
    elif b and b.kind in ("set_limit", "set_ceiling", "this_order_only"):
        refused = _ACTION_NEGATION.search(norm_own) and _amount_in_text(b.amount, own)
        budget_clarification = "refused_amount_not_limit" if refused else "budget_amount_not_in_user_words"

    has_tighter_constraint = has_tighter_diet or has_tighter_budget

    # --- Shared confirmation eligibility gate (P0-3) ---
    confirm_check = confirm_gate.verify_confirmation_eligibility(
        raw_message,
        pending_items,
        expected_confirmation_id=pending_confirmation_id,
        provided_confirmation_id=shown_confirmation_id,
        asked_elsewhere=asked_elsewhere,
        quoted_override=quoted,
        classifier_label=classifier_label,
        has_tighter_constraint=has_tighter_constraint,
        is_negated=frame.is_negated,
        needs_clarification=frame.needs_clarification or bool(frame.extraction_errors),
    )
    explicit_verified = (
        frame.intent == "confirm_order"
        and current_phase in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION")
        and frame.confidence >= MIN_STATE_CHANGING_CONFIDENCE
        and bool(pending_confirmation_id)
        and confirm_check.eligible
    )

    flags: dict[str, Any] = {
        "explicit_confirmation_verified": explicit_verified,
        "is_weak_acknowledgement": is_weak_ack,
        "contains_quoted_text": quoted,
        "asked_elsewhere": confirm_check.asked_elsewhere_blocked,
        "has_tighter_constraint": has_tighter_constraint,
    }

    # Priority 1: tighter safety/diet/budget constraint MUST run before needs_clarification or confirmation!
    if has_tighter_constraint:
        payload: dict[str, Any] = {"tightens_constraints": True}
        diet_items = [tuple(sorted(s.model_dump(exclude_none=True).items())) for s in model_tight_diet]
        if parsed_own:
            for a in parsed_own.allergens:
                diet_items.append((("kind", "allergy"), ("value", a)))
            if parsed_own.diet:
                diet_items.append((("kind", "diet_restriction"), ("value", parsed_own.diet)))
        if diet_items:
            payload["dietary_statements"] = tuple(dict.fromkeys(diet_items))
        if has_unresolved_allergy:
            payload["has_unresolved_allergy"] = True
        payload.update(budget_payload)
        return make_event(event_id, "CONSTRAINT_UPDATED", **payload), flags

    # Priority 2: explicit clearing of provisional / unresolved allergy
    if clears_allergy:
        return make_event(event_id, "CONSTRAINT_UPDATED", tightens_constraints=False, has_unresolved_allergy=False), flags

    # Priority 3: extraction errors, unresolved ambiguity, or budget clarification
    if budget_clarification and frame.intent != "confirm_order":
        if budget_clarification == "uncorroborated_or_negated_change_limit" and (frame.is_negated or (b and b.is_negated)):
            budget_clarification = "negated_change_limit"
        return make_event(event_id, "CLARIFICATION_NEEDED", reason=budget_clarification), flags
    if frame.extraction_errors or frame.needs_clarification or frame.intent == "clarification":
        reason = frame.clarification_reason or (
            frame.extraction_errors[0].code if frame.extraction_errors else "ambiguous"
        )
        return make_event(event_id, "CLARIFICATION_NEEDED", reason=reason), flags

    intent = frame.intent
    # Priority 4: low confidence must never silently authorize a state-changing intent
    if intent in _STATE_CHANGING_INTENTS and frame.confidence < MIN_STATE_CHANGING_CONFIDENCE:
        return make_event(event_id, "CLARIFICATION_NEEDED", reason="low_confidence"), flags
    if intent == "set_constraint" and b and b.kind in ("lift_limit", "change_limit") and frame.confidence < MIN_STATE_CHANGING_CONFIDENCE:
        return make_event(event_id, "CLARIFICATION_NEEDED", reason="low_confidence"), flags

    if intent == "confirm_order" and confirm_check.reason == "asks_for_change":
        # "yes and make it three": never the old preview, and not a guess at the edit either
        return make_event(event_id, "CLARIFICATION_NEEDED", reason="confirmation_with_change"), flags
    if intent == "confirm_order":
        ev_args: dict[str, Any] = {}
        if shown_confirmation_id:
            ev_args["confirmation_id"] = shown_confirmation_id
        return make_event(event_id, "USER_CONFIRMED_EXPLICIT", **ev_args), flags
    if intent == "decline_order":
        if frame.is_negated:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_decline_order"), flags
        if quoted or is_question:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_or_quoted_decline_order"), flags
        own_is_no = bool(own.strip() and nlu.is_no(own))
        if _ACTION_NEGATION.search(norm_own) and not own_is_no:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_or_quoted_decline_order"), flags
        if not own_is_no and not re.search(r"\b(?:decline|don'?t place|do not place|cancel preview|nahi chahiye)\b", norm_own):
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="uncorroborated_decline_order"), flags
        return make_event(event_id, "USER_DECLINED"), flags
    if intent == "postpone_order":
        if frame.is_negated:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_postpone_order"), flags
        if quoted or is_question or _NEGATED_POSTPONE.search(norm_own):
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_or_quoted_postpone_order"), flags
        own_is_postpone = bool(own.strip() and nlu.is_postponement(own))
        if not own_is_postpone and not re.search(r"\b(?:later|wait|hold on|abhi nahi|baad mein)\b", norm_own):
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="uncorroborated_postpone_order"), flags
        return make_event(event_id, "USER_POSTPONED"), flags
    if intent == "preview_order":
        kind: EventKind = (
            "SHOW_PREVIEW_REQUESTED"
            if current_phase in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION")
            else "PREVIEW_REQUESTED"
        )
        return make_event(event_id, kind), flags
    if intent == "view_cart":
        return make_event(event_id, "VIEW_CART_REQUESTED"), flags
    if intent == "search_restaurants":
        return make_event(
            event_id,
            "SEARCH_REQUESTED",
            query=frame.search_query or frame.restaurant_query or "",
            cuisine=frame.cuisine or "",
        ), flags
    if intent == "get_menu":
        return make_event(event_id, "MENU_REQUESTED", restaurant_id=frame.restaurant_id or ""), flags
    if intent == "get_suggestions":
        return make_event(event_id, "SUGGESTIONS_REQUESTED"), flags
    if intent == "get_order_history":
        return make_event(event_id, "ORDER_HISTORY_REQUESTED"), flags
    if intent == "cart_edit":
        if frame.is_negated:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_cart_edit"), flags
        if not frame.cart_operations:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="empty_cart_operations"), flags
        if any(op.quantity_missing for op in frame.cart_operations):
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="missing_quantity"), flags
        if not _corroborates_cart_edit(raw_message, own, frame.cart_operations):
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="uncorroborated_or_quoted_cart_edit"), flags
        ops = tuple(tuple(sorted(op.model_dump(exclude_none=True).items())) for op in frame.cart_operations)
        return make_event(event_id, "CART_EDIT_REQUESTED", operations=ops), flags
    if intent == "track_order":
        return make_event(event_id, "ORDER_TRACK_REQUESTED", order_id=frame.order_id or ""), flags
    if intent == "cancel_order":
        if frame.is_negated:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_cancel_order"), flags
        if not _corroborates_cancel(raw_message, own):
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_quoted_or_uncorroborated_cancel"), flags
        return make_event(
            event_id,
            "ORDER_CANCEL_REQUESTED",
            order_id=frame.order_id if frame.order_id and frame.order_id.lower() in raw_message.lower() else "",  # said, not guessed
            reason=frame.cancel_reason or "",
        ), flags
    if intent == "set_constraint":
        payload = {"tightens_constraints": False}
        if b and b.kind == "change_limit":
            if b.is_negated or frame.is_negated:
                return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_change_limit"), flags
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="uncorroborated_or_negated_change_limit"), flags
        if b and b.kind == "lift_limit":
            if b.is_negated or frame.is_negated:
                return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_lift_limit"), flags
            if not _corroborates_lift_limit(raw_message, own):
                return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_quoted_or_uncorroborated_lift_limit"), flags
            payload["lift_limit"] = True
            if nlu.lifts_once(own):
                payload["this_order_only"] = True
            return make_event(event_id, "CONSTRAINT_UPDATED", **payload), flags
        if b and b.kind == "refuse_amount":
            # A refused amount is never stored as a budget limit (Stage 0 C4).
            return make_event(event_id, "QUESTION_ASKED"), flags
        if is_pure_ingredient_q:
            return make_event(event_id, "QUESTION_ASKED"), flags
        if any(s.kind == "clear_provisional" for s in frame.dietary_statements) and not clears_allergy:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="uncorroborated_clear_allergy"), flags
        return make_event(event_id, "CONSTRAINT_UPDATED", **payload), flags
    if intent == "question":
        return make_event(event_id, "QUESTION_ASKED"), flags
    return make_event(event_id, "CLARIFICATION_NEEDED", reason="unsupported_or_unknown"), flags
