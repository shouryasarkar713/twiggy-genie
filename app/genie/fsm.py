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
from typing import Any, Literal

from . import nlu
from .intent_frame import IntentFrame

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
    in_flight_event_id: str | None = None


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

    # Always allow recovery from ERROR_RECOVERY.
    if kind == "RECOVER":
        if phase != "ERROR_RECOVERY":
            return _reject(state, "INVALID_TRANSITION", f"Cannot recover from phase {phase}.")
        next_phase: ConversationPhase = "BROWSING" if context.has_cart_items else "IDLE"
        return _accept(
            replace(_clear_pending(state), phase=next_phase, last_error_code=None, in_flight_event_id=None),
            event.event_id,
            (_reply_effect("recovered"),),
        )

    # Always allow recording side-effect failure safely (clears unverified pending preview).
    if kind == "SIDE_EFFECT_FAILED":
        error_code = str(event.get("error_code") or "SIDE_EFFECT_ERROR")
        keep_preview = bool(event.get("keep_existing_preview", False)) and phase in (
            "PREVIEW_PENDING",
            "AWAITING_RECONFIRMATION",
        )
        base = state if keep_preview else _clear_pending(state)
        return _accept(
            replace(base, phase="ERROR_RECOVERY", last_error_code=error_code, in_flight_event_id=None),
            event.event_id,
            (
                Effect(kind="RECORD_ERROR", reason=error_code),
                _reply_effect("recoverable_failure", reason=error_code),
            ),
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
        new_max = event.get("max_total")
        unresolved = event.get("has_unresolved_allergy")
        next_max = state.active_max_total
        if lift_limit:
            next_max = None
        elif isinstance(new_max, int) and not isinstance(new_max, bool) and new_max >= 0:
            if next_max is None or changes_limit:
                next_max = new_max
            else:
                next_max = min(next_max, new_max)
        updated = replace(
            state,
            has_unresolved_allergy=state.has_unresolved_allergy if unresolved is None else bool(unresolved),
            active_max_total=next_max,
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
        if not context.explicit_confirmation_verified:
            return _reject(
                state,
                "UNVERIFIED_CONFIRMATION",
                "Model intent alone is not sufficient authorization to place an order.",
                (_reply_effect("confirmation_request", reason="unverified"),),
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
        return _accept(
            replace(state, in_flight_event_id=event.event_id),
            event.event_id,
            (_tool_effect("place_order", **args),),
        )

    if kind == "RECONFIRMATION_REQUIRED":
        if phase != "PREVIEW_PENDING":
            return _reject(state, "INVALID_TRANSITION", f"Cannot require reconfirmation in phase {phase}.")
        reconf_id = event.get("reconfirmation_id")
        if not reconf_id:
            return _reject(state, "MISSING_RECONFIRMATION_ID", "reconfirmation_id is required.")
        return _accept(
            replace(
                state,
                phase="AWAITING_RECONFIRMATION",
                pending_reconfirmation_id=str(reconf_id),
                in_flight_event_id=None,
            ),
            event.event_id,
            (_reply_effect("confirmation_request", reason="reconfirmation_required"),),
        )

    if kind == "ORDER_PLACED":
        if phase not in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION"):
            return _reject(state, "INVALID_TRANSITION", f"Cannot complete order in phase {phase}.")
        order_id = event.get("order_id")
        if not order_id:
            return _reject(state, "MISSING_ORDER_ID", "order_id is required from authoritative backend.")
        return _accept(
            replace(
                _clear_pending(state),
                phase="ORDER_COMPLETED",
                last_order_id=str(order_id),
                active_max_total=None,
                clarification_reason=None,
                clarification_kind=None,
                in_flight_event_id=None,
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
        next_state = replace(
            _clear_pending(state),
            phase="EDITING_CART",
            clarification_reason=None,
            clarification_kind=None,
        )
        effects_list: list[Effect] = []
        if had_preview:
            effects_list.append(Effect(kind="INVALIDATE_PREVIEW", reason="cart_edit_requested"))
        effects_list.append(_tool_effect("change_cart", **event.as_dict()))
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

    if kind == "PREVIEW_READY":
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
        return _accept(state, event.event_id, (_tool_effect("cancel_order", **args),))

    if kind == "ORDER_CANCELLED":
        return _accept(
            replace(_clear_pending(state), phase="CANCELLED", in_flight_event_id=None),
            event.event_id,
            (_reply_effect("order_cancelled"),),
        )

    return _reject(state, "UNSUPPORTED_EVENT", f"Unsupported event kind '{kind}'.")


def event_from_intent_frame(
    frame: IntentFrame,
    *,
    event_id: str,
    raw_message: str,
    current_phase: ConversationPhase,
    pending_items: list[tuple[str, int]] | None = None,
) -> tuple[Event, dict[str, Any]]:
    """Explicit adapter from a validated IntentFrame (Stage 1) to an FSM Event + context flags.

    Security contract:
    - Never marks `explicit_confirmation_verified=True` solely because `frame.intent == "confirm_order"`.
    - Delegates confirmation eligibility to existing deterministic guards in `app.genie.nlu`.
    - Always prioritizes new/tighter dietary, allergy, or budget statements over confirmation.
    """
    is_weak_ack = nlu.is_acknowledgement(raw_message)
    is_question = "?" in raw_message or "\uff1f" in raw_message or "\u061f" in raw_message
    quoted = frame.contains_quoted_text or bool(nlu._QUOTED.search(raw_message.lower()))
    has_tighter_diet = any(
        s.kind in ("allergy", "diet_restriction", "adverse_reaction") and not s.is_negated
        for s in frame.dietary_statements
    )
    has_unresolved_allergy = any(
        s.kind in ("allergy", "adverse_reaction") and not s.is_negated and s.is_uncertain
        for s in frame.dietary_statements
    )
    has_tighter_budget = bool(
        frame.budget
        and frame.budget.kind in ("set_limit", "set_ceiling", "change_limit")
        and not frame.budget.is_negated
        and not (frame.budget.kind == "change_limit" and frame.is_negated)
    )
    has_tighter_constraint = has_tighter_diet or has_tighter_budget

    explicit_verified = False
    if frame.intent == "confirm_order" and current_phase in ("PREVIEW_PENDING", "AWAITING_RECONFIRMATION"):
        explicit_verified = (
            not is_weak_ack
            and not is_question
            and not quoted
            and not has_tighter_constraint
            and not frame.is_negated
            and not frame.needs_clarification
            and nlu.confirms_order(raw_message, pending_items or [])
        )

    flags: dict[str, Any] = {
        "explicit_confirmation_verified": explicit_verified,
        "is_weak_acknowledgement": is_weak_ack,
        "contains_quoted_text": quoted,
        "has_tighter_constraint": has_tighter_constraint,
    }

    # Priority 1: extraction errors or unresolved ambiguity -> clarification
    if frame.extraction_errors or frame.needs_clarification or frame.intent == "clarification":
        reason = frame.clarification_reason or (
            frame.extraction_errors[0].code if frame.extraction_errors else "ambiguous"
        )
        return make_event(event_id, "CLARIFICATION_NEEDED", reason=reason), flags

    # Priority 2: tighter safety/budget constraint must NEVER disappear during a pending preview
    if has_tighter_constraint:
        payload: dict[str, Any] = {"tightens_constraints": True}
        if has_tighter_diet:
            payload["dietary_statements"] = tuple(
                tuple(sorted(s.model_dump(exclude_none=True).items()))
                for s in frame.dietary_statements
                if s.kind in ("allergy", "diet_restriction", "adverse_reaction") and not s.is_negated
            )
        if has_unresolved_allergy:
            payload["has_unresolved_allergy"] = True
        if has_tighter_budget and frame.budget is not None and frame.budget.amount is not None:
            payload["max_total"] = frame.budget.amount
            payload["budget_kind"] = frame.budget.kind
            if frame.budget.kind == "change_limit":
                payload["changes_limit"] = True
            if frame.budget.is_standing or frame.budget.kind == "set_ceiling":
                payload["is_standing_ceiling"] = True
        return make_event(event_id, "CONSTRAINT_UPDATED", **payload), flags

    intent = frame.intent
    if intent == "confirm_order":
        return make_event(event_id, "USER_CONFIRMED_EXPLICIT"), flags
    if intent == "decline_order":
        if frame.is_negated:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_decline_order"), flags
        return make_event(event_id, "USER_DECLINED"), flags
    if intent == "postpone_order":
        if frame.is_negated:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_postpone_order"), flags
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
    if intent == "cart_edit":
        if frame.is_negated:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_cart_edit"), flags
        if not frame.cart_operations:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="empty_cart_operations"), flags
        ops = tuple(tuple(sorted(op.model_dump(exclude_none=True).items())) for op in frame.cart_operations)
        return make_event(event_id, "CART_EDIT_REQUESTED", operations=ops), flags
    if intent == "track_order":
        return make_event(event_id, "ORDER_TRACK_REQUESTED", order_id=frame.order_id or ""), flags
    if intent == "cancel_order":
        if frame.is_negated:
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_cancel_order"), flags
        return make_event(
            event_id,
            "ORDER_CANCEL_REQUESTED",
            order_id=frame.order_id or "",
            reason=frame.cancel_reason or "",
        ), flags
    if intent == "set_constraint":
        payload = {"tightens_constraints": False}
        if frame.budget and frame.budget.kind == "change_limit" and (frame.budget.is_negated or frame.is_negated):
            return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_change_limit"), flags
        if frame.budget and frame.budget.kind == "lift_limit":
            if frame.budget.is_negated or frame.is_negated:
                return make_event(event_id, "CLARIFICATION_NEEDED", reason="negated_lift_limit"), flags
            payload["lift_limit"] = True
        elif frame.budget and frame.budget.kind == "refuse_amount":
            # A refused amount is never stored as a budget limit (Stage 0 C4).
            return make_event(event_id, "QUESTION_ASKED"), flags
        return make_event(event_id, "CONSTRAINT_UPDATED", **payload), flags
    if intent == "question":
        return make_event(event_id, "QUESTION_ASKED"), flags
    return make_event(event_id, "CLARIFICATION_NEEDED", reason="unsupported_or_unknown"), flags
