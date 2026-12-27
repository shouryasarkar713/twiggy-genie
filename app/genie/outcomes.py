"""What a turn did, taken from the record of its calls and from the saved cart; never from what a model wrote.

The model proposes and may ask. Whether something was added, removed, ordered or cancelled is said by this module."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

WRITES = ("add_to_cart", "update_cart_item", "replace_cart_item", "apply_cart_changes", "clear_cart", "place_order", "cancel_order")
CART_WRITES = WRITES[:5]
_UNKNOWN = ("UNKNOWN_OUTCOME", "INTERNAL_ERROR")  # the answer to a write was lost, and the record could not settle it
_ITEM = re.compile(r"\s*(?:[-•*]|\d+[.)])\s+\S")
_DONE = re.compile(r"\b(?:added|put|updated|replaced|swapped|changed|removed|cleared|placed|cancelled|ordered|done)\b", re.I)


@dataclass
class TurnOutcome:
    requested: str | None = None              # the user's words, when they asked for a change
    operations: list[dict] = field(default_factory=list)  # each proposed write: name, status, code
    cart_before: dict[str, int] = field(default_factory=dict)
    cart_after: dict[str, int] = field(default_factory=dict)
    orders: list[dict] = field(default_factory=list)      # placed or cancelled by this turn
    unfulfilled: str | None = None            # asked for, now or earlier, and still not done

    @property
    def changed(self) -> bool:
        return self.cart_before != self.cart_after

    def any(self, status: str, names=WRITES) -> bool:
        return any(o["status"] == status and o["name"] in names for o in self.operations)

    def to_dict(self) -> dict:
        return {**asdict(self), "changed": self.changed}


def _status(entry: dict) -> str:
    if entry["ok"]:
        return "committed"
    if entry["code"] in _UNKNOWN:
        return "unknown"
    return "not_saved" if entry["code"] == "ROLLED_BACK" else "rejected"  # passed its own checks, dropped with the rest


def collect(ledger: list[dict], before: dict[str, int], after: dict[str, int], events: list[dict], *,
            requested: str | None = None, unfulfilled: str | None = None) -> TurnOutcome:
    operations = [{"name": e["name"], "status": _status(e), "code": e["code"]} for e in ledger
                  if e["name"] in WRITES and not (e.get("args") or {}).get("dry_run")]
    return TurnOutcome(requested, operations, dict(before), dict(after), list(events), unfulfilled)


def cart_line(cart: dict, changed: bool) -> str:
    if not cart["items"]:
        return "Your cart is now empty." if changed else "Your cart is empty."
    lines = ", ".join(f"{i['quantity']} × {i['name']}" for i in cart["items"])
    return f"Your cart {'now' if changed else 'still'} has {lines} (total ₹{cart['total']})."


_ABOUT_THE_CART = re.compile(r"\b(?:cart|basket|order|now|has|have|both|total)\b|₹", re.I)


def questions(text: str, lead: bool = False) -> str:
    """Of the model's text after an attempted change: what it asks, and the options it lists. Its account of what happened
    is left out, because the record says that. `lead` keeps the sentence that introduces a question, if it is not about the cart."""
    kept = []
    for line in text.split("\n"):
        if _ITEM.match(line):
            if not _DONE.search(line):
                kept.append(line.strip())
            continue
        said = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", line) if s.strip()]
        asks = [s.endswith(("?", "？")) and not _DONE.search(s) for s in said]
        asked = [s for n, s in enumerate(said) if asks[n] or (
            lead and any(asks[n + 1:n + 2]) and not _DONE.search(s) and not _ABOUT_THE_CART.search(s))]
        if asked:
            kept.append(" ".join(asked))
    return "\n".join(kept)


def unknown_text(outcome: TurnOutcome, cart: dict | None) -> str:
    """The one honest answer when neither the reply nor the record says whether a write happened."""
    if outcome.any("unknown", ("place_order",)):
        return ("I could not confirm whether your order was placed. Please check your orders before trying again, so that it is not "
                "ordered twice.")
    if outcome.any("unknown", ("cancel_order",)):
        return "I could not confirm whether your order was cancelled. Please check your orders before trying again."
    shown = f" {cart_line(cart, True)}" if cart else ""
    return f"I could not confirm whether your cart was changed. Please check it before trying again.{shown}"
