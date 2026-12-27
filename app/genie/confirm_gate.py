"""Shared authoritative confirmation-eligibility gate used by both live agent and FSM adapter.

Single source of truth for whether a user's message is eligible to confirm a pending order preview.
Does NOT replace the backend's single-use, ownership, expiry, and cart-version checks in `orders.place`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import nlu


@dataclass(frozen=True)
class ConfirmationEligibility:
    eligible: bool
    reason: str
    quoted: bool = False
    is_weak_ack: bool = False
    asked_elsewhere_blocked: bool = False
    id_mismatch: bool = False


_PORTION_TALK = re.compile(r"\b(?:plates?|portions?|kar do|kardo|kar dijiye|just|only|sirf|bas|more)\b")


def asks_for_change(pending_items: list, message: str) -> bool:
    """The user's own words ask for an edit, or count food differently from what the preview holds: the preview no
    longer answers this message. Quoted words, questions and numbers that count nothing change nothing."""
    if nlu.asks_to_edit(message):
        return True
    parsed = nlu.parse(nlu.own_words(message))
    held = [quantity for _, quantity in pending_items]
    return (parsed.quantity is not None and parsed.quantity != sum(held) and parsed.quantity not in held
            and bool(parsed.dishes or _PORTION_TALK.search(parsed.text)))


def bare_yes_to_something_else(pending: dict | bool | None, message: str) -> bool:
    """A question was asked after the preview, so a yes that does not name the order may be answering that."""
    asked = bool(pending.get("asked_elsewhere")) if isinstance(pending, dict) else bool(pending)
    return asked and not nlu.names_the_order(message)


def verify_confirmation_eligibility(
    message: str,
    pending_items: list[tuple[str, int]] | None,
    *,
    expected_confirmation_id: str | None,
    provided_confirmation_id: str | None = None,
    asked_elsewhere: bool = False,
    quoted_override: bool = False,
    classifier_label: str | None = None,
    has_tighter_constraint: bool = False,
    is_negated: bool = False,
    needs_clarification: bool = False,
) -> ConfirmationEligibility:
    """Evaluate confirmation eligibility identically across the live path and FSM adapter."""
    is_weak = nlu.is_acknowledgement(message)
    quoted = bool(
        quoted_override
        or nlu._QUOTED.search(message.lower())
        or nlu._QUOTATION.search(message)
        or nlu.only_others_ask(message)
    )
    if not expected_confirmation_id:
        return ConfirmationEligibility(
            eligible=False,
            reason="missing_confirmation_id",
            quoted=quoted,
            is_weak_ack=is_weak,
            id_mismatch=True,
        )
    if provided_confirmation_id != expected_confirmation_id:
        return ConfirmationEligibility(
            eligible=False,
            reason="confirmation_id_mismatch",
            quoted=quoted,
            is_weak_ack=is_weak,
            id_mismatch=True,
        )
    if has_tighter_constraint:
        return ConfirmationEligibility(eligible=False, reason="constraint_updated", quoted=quoted, is_weak_ack=is_weak)
    if is_negated:
        return ConfirmationEligibility(eligible=False, reason="negated", quoted=quoted, is_weak_ack=is_weak)
    if needs_clarification:
        return ConfirmationEligibility(eligible=False, reason="needs_clarification", quoted=quoted, is_weak_ack=is_weak)
    if quoted:
        return ConfirmationEligibility(eligible=False, reason="quoted_text", quoted=True, is_weak_ack=is_weak)
    if is_weak:
        return ConfirmationEligibility(eligible=False, reason="weak_ack", quoted=False, is_weak_ack=True)
    if asks_for_change(pending_items or [], message):  # "yes and make it three": the preview on screen is not what they want
        return ConfirmationEligibility(eligible=False, reason="asks_for_change", quoted=False, is_weak_ack=False)
    if nlu.never_confirms(message):
        return ConfirmationEligibility(eligible=False, reason="never_confirms", quoted=False, is_weak_ack=False)
    if bare_yes_to_something_else(asked_elsewhere, message):
        return ConfirmationEligibility(
            eligible=False,
            reason="bare_yes_to_something_else",
            quoted=False,
            is_weak_ack=False,
            asked_elsewhere_blocked=True,
        )
    if classifier_label is not None:
        if classifier_label == "EXPLICIT_CONFIRM":
            return ConfirmationEligibility(eligible=True, reason="classifier_verified")
        return ConfirmationEligibility(eligible=False, reason=f"classifier_{classifier_label.lower()}")
    if nlu.confirms_order(message, pending_items or []):
        return ConfirmationEligibility(eligible=True, reason="deterministic_verified")
    return ConfirmationEligibility(eligible=False, reason="unverified")
