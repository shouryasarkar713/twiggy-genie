"""Stage 3 deterministic reply helpers using ordinary Python functions.

No template engine and no LLM calls. Every success response, rupee amount, quantity, ETA,
order ID, and status MUST come strictly from an authoritative handler result.
Used by the state machine path (`orchestrator.py`). The default path words its results in `outcomes.py` and `agent.py`.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..errors import REFUSALS
from .structured import redact_secrets


@dataclass(frozen=True)
class ReplyResult:
    kind: str
    text: str
    grounded: bool = True
    action_succeeded: bool | None = None


def money(value: int) -> str:
    return f"₹{value}"


def _error_parts(result: dict) -> tuple[str, str, dict]:
    err = result.get("error") if isinstance(result.get("error"), dict) else {}
    code = str(err.get("code") or "UNKNOWN_ERROR")
    message = str(err.get("message") or "The request could not be completed.")
    details = err.get("details") if isinstance(err.get("details"), dict) else {}
    return code, message, details


_UNKNOWN_OUTCOME_CODES = frozenset({
    "TIMEOUT",
    "CONNECTION_ERROR",
    "TRANSPORT_ERROR",
    "INTERNAL_ERROR",
    "UNKNOWN_OUTCOME",
    "EFFECT_EXCEPTION",
    "INVALID_EFFECT_RESULT",
    "MISSING_OK_FIELD",
})


def _unproven(code: str) -> bool:
    """Only a code the shop is known to refuse with shows that nothing happened. Any other may hide a write that went through."""
    return code in _UNKNOWN_OUTCOME_CODES or code not in REFUSALS


def _is_missing_or_invalid_ok(result: object) -> bool:
    return not isinstance(result, dict) or "ok" not in result or not isinstance(result.get("ok"), bool)


def unknown_outcome(action: str = "order", *, reason: str | None = None) -> ReplyResult:
    """Explicit uncertain-outcome response (P1-12).

    Never claims success or definite failure when the backend outcome could not be verified.
    """
    safe = redact_secrets(reason) if reason else ""
    detail = f" ({safe})" if safe else ""
    if action == "order":
        text = (
            f"I could not confirm whether your order was placed{detail}. "
            "Please check your order history before retrying so you do not place a duplicate."
        )
    elif action == "cancel":
        text = (
            f"I could not confirm whether your order was cancelled{detail}. "
            "Please check your order status before trying again."
        )
    else:
        text = (
            f"I could not confirm whether your cart was updated{detail}. "
            "Please view your cart before trying again."
        )
    return ReplyResult(kind="unknown_outcome", text=text, grounded=True, action_succeeded=None)


def action_success(summary: str, *, details: str | None = None) -> ReplyResult:
    text = f"{summary.strip()} {details.strip()}" if details else summary.strip()
    return ReplyResult(kind="action_success", text=text, grounded=True, action_succeeded=True)


def clarification_request(reason: str, *, options: list[str] | None = None) -> ReplyResult:
    text = reason.strip() or "Could you clarify what you would like to do?"
    if options:
        choices = ", ".join(options[:5])
        text = f"{text} Options: {choices}."
    return ReplyResult(kind="clarification_request", text=text, grounded=True, action_succeeded=None)


def missing_or_ambiguous_item(
    item_name: str,
    *,
    alternatives: list[dict] | None = None,
    reason: str = "not_found",
) -> ReplyResult:
    if reason == "ambiguous":
        base = f"I found more than one match for {item_name}. Which one would you like?"
    else:
        base = f"I could not find {item_name} matching your requirements."
    if alternatives:
        names = [f"{a['name']} ({money(a['price'])})" if "price" in a else str(a["name"]) for a in alternatives[:3] if a.get("name")]
        if names:
            base += f" Closest options: {', '.join(names)}."
    return ReplyResult(kind="missing_or_ambiguous_item", text=base, grounded=True, action_succeeded=False)


def cart_summary(cart_result: dict) -> ReplyResult:
    if not cart_result.get("ok"):
        code, message, _ = _error_parts(cart_result)
        return ReplyResult(kind="cart_error", text=f"Could not read your cart ({code}): {message}", grounded=True, action_succeeded=False)
    cart = cart_result.get("cart")
    if not isinstance(cart, dict) or not isinstance(cart.get("items"), list):
        return ReplyResult(
            kind="cart_unavailable",
            text="Cart data was incomplete.",
            grounded=False,
            action_succeeded=False,
        )
    if not cart["items"]:
        return ReplyResult(kind="cart_summary", text="Your cart is empty.", grounded=True, action_succeeded=True)
    total = cart.get("total")
    eta = cart.get("eta_minutes")
    if total is None or eta is None:
        return ReplyResult(
            kind="cart_unavailable",
            text="Cart data was incomplete.",
            grounded=False,
            action_succeeded=False,
        )
    restaurant_info = cart.get("restaurant") if isinstance(cart.get("restaurant"), dict) else {}
    restaurant = restaurant_info.get("name") or "your restaurant"
    lines = [f"Your cart ({restaurant}):"]
    for item in cart["items"]:
        if not isinstance(item, dict) or any(k not in item for k in ("quantity", "name", "line_total")):
            return ReplyResult(
                kind="cart_unavailable",
                text="Cart data was incomplete.",
                grounded=False,
                action_succeeded=False,
            )
        lines.append(f"• {item['quantity']} × {item['name']} = {money(item['line_total'])}")
    lines.append(f"Total with fees and tax: {money(total)}, about {eta} minutes.")
    lines.extend(str(w) for w in (cart.get("warnings") or []))
    return ReplyResult(kind="cart_summary", text="\n".join(lines), grounded=True, action_succeeded=True)


def cart_change_result(
    cart_result: dict,
    *,
    change_description: str = "",
    staged_unless_applied: bool = False,
) -> ReplyResult:
    if _is_missing_or_invalid_ok(cart_result):
        return unknown_outcome("cart", reason="missing status from backend")
    if cart_result["ok"] is False:
        code, message, details = _error_parts(cart_result)
        if _unproven(code):
            return unknown_outcome("cart", reason=message)
        if code in ("UNSAFE_DISH", "AVOIDED_FOOD"):
            return restriction_refusal({"code": code, "message": message, "details": details})
        if code in ("OVER_BUDGET", "OVER_DEFAULT_BUDGET"):
            return budget_refusal({"code": code, "message": message, "details": details})
        if code == "CART_CHANGED":  # it may be this very request, saved the first time and asked for again after a lost reply
            return ReplyResult(
                kind="cart_change_refused",
                text=f"This request was not applied, because your cart is no longer as it was: {message} An earlier request may already "
                     "have been saved, so please check your cart first.",
                grounded=True,
                action_succeeded=False,
            )
        return ReplyResult(
            kind="cart_change_refused",
            text=f"Nothing was changed: {message}",
            grounded=True,
            action_succeeded=False,
        )
    summary = cart_summary(cart_result)
    if not summary.grounded or not summary.action_succeeded:
        return summary
    applied = cart_result.get("applied")
    if applied is False:
        return ReplyResult(
            kind="cart_dry_run",
            text="Dry run only — no changes were saved to your cart.\n" + summary.text,
            grounded=True,
            action_succeeded=None,
        )
    if cart_result.get("staged") is True or (staged_unless_applied and applied is not True):
        return ReplyResult(
            kind="cart_staged",
            text="These cart changes are staged and have NOT been saved yet.\n" + summary.text,
            grounded=True,
            action_succeeded=None,
        )
    prefix = f"{change_description.strip()}\n" if change_description.strip() else "Cart updated.\n"
    return ReplyResult(kind="cart_updated", text=prefix + summary.text, grounded=True, action_succeeded=True)


def preview_summary(preview_result: dict) -> ReplyResult:
    if not preview_result.get("ok"):
        code, message, details = _error_parts(preview_result)
        if code in ("OVER_BUDGET", "OVER_DEFAULT_BUDGET"):
            return budget_refusal({"code": code, "message": message, "details": details})
        if code in ("UNSAFE_DISH", "AVOIDED_FOOD"):
            return restriction_refusal({"code": code, "message": message, "details": details})
        return ReplyResult(
            kind="preview_refused",
            text=f"I could not prepare the order preview. {message} Nothing is ordered.",
            grounded=True,
            action_succeeded=False,
        )
    preview = preview_result.get("preview")
    if not isinstance(preview, dict) or not isinstance(preview.get("cart"), dict):
        return ReplyResult(
            kind="preview_unavailable",
            text="Order preview data was incomplete. Nothing is ordered.",
            grounded=False,
            action_succeeded=False,
        )
    cart = preview["cart"]
    required_cart = ("subtotal", "delivery_fee", "platform_fee", "gst", "total", "eta_minutes")
    if (
        not isinstance(cart.get("items"), list)
        or any(cart.get(k) is None for k in required_cart)
        or not preview.get("delivery_address")
    ):
        return ReplyResult(
            kind="preview_unavailable",
            text="Order preview data was incomplete. Nothing is ordered.",
            grounded=False,
            action_succeeded=False,
        )
    restaurant_info = cart.get("restaurant") if isinstance(cart.get("restaurant"), dict) else {}
    restaurant = restaurant_info.get("name") or "restaurant"
    lines = [f"Order preview from {restaurant}:"]
    for item in cart["items"]:
        if not isinstance(item, dict) or any(k not in item for k in ("quantity", "name", "unit_price", "line_total")):
            return ReplyResult(
                kind="preview_unavailable",
                text="Order preview data was incomplete. Nothing is ordered.",
                grounded=False,
                action_succeeded=False,
            )
        lines.append(f"• {item['quantity']} × {item['name']} @ {money(item['unit_price'])} = {money(item['line_total'])}")
    lines.append(
        f"Items {money(cart['subtotal'])} + delivery {money(cart['delivery_fee'])} "
        f"+ platform fee {money(cart['platform_fee'])} + GST {money(cart['gst'])} = total {money(cart['total'])}"
    )
    lines.append(f"Arrives in about {cart['eta_minutes']} minutes to {preview['delivery_address']}.")
    if preview.get("needs_reconfirmation") and preview.get("reconfirmation_reasons"):
        reasons = " and ".join(str(r) for r in preview["reconfirmation_reasons"])
        lines.append(f"Heads up: {reasons}, so I will ask you to confirm twice.")
    lines.append('Nothing is ordered yet. Say "yes" to place this order.')
    return ReplyResult(kind="preview_summary", text="\n".join(lines), grounded=True, action_succeeded=True)


def confirmation_request(pending: dict | None) -> ReplyResult:
    if not isinstance(pending, dict) or pending.get("total") is None:
        return ReplyResult(
            kind="no_pending_preview",
            text="There is no order preview waiting for confirmation right now. Nothing is ordered.",
            grounded=True,
            action_succeeded=None,
        )
    try:
        total_int = int(pending["total"])
    except (TypeError, ValueError):
        return ReplyResult(
            kind="confirmation_unavailable",
            text="Pending preview total was incomplete. Nothing is ordered.",
            grounded=False,
            action_succeeded=False,
        )
    total = money(total_int)
    if pending.get("reconfirmation_id"):
        return ReplyResult(
            kind="reconfirmation_request",
            text=f'This order ({total}) needs a second clear confirmation: say "yes, place it" to order, or "no" to keep your cart.',
            grounded=True,
            action_succeeded=None,
        )
    return ReplyResult(
        kind="confirmation_request",
        text=f'Your {total} order preview is still waiting. Say "yes, place it" to order, or "no" if you do not want to place it.',
        grounded=True,
        action_succeeded=None,
    )


def order_placed(order_result: dict) -> ReplyResult:
    if _is_missing_or_invalid_ok(order_result):
        return unknown_outcome("order", reason="missing status from backend")
    if order_result["ok"] is False:
        code, message, details = _error_parts(order_result)
        if _unproven(code):
            return unknown_outcome("order", reason=message)
        if code == "RECONFIRMATION_REQUIRED":
            reasons = " and ".join(str(r) for r in (details.get("reasons") or ["additional confirmation is required"]))
            total = money(int(details["total"])) if isinstance(details.get("total"), int) and not isinstance(details.get("total"), bool) else "this"
            return ReplyResult(
                kind="reconfirmation_required",
                text=f'Please confirm once more: {reasons}. Should I really place this {total} order? Say "yes, place it" to go ahead.',
                grounded=True,
                action_succeeded=False,
            )
        if code == "CONFIRMATION_ALREADY_USED" and details.get("order_id"):
            return ReplyResult(
                kind="duplicate_order_prevented",
                text=f"Your order {details['order_id']} was already placed. I did not place a duplicate.",
                grounded=True,
                action_succeeded=False,
            )
        return ReplyResult(
            kind="order_not_placed",
            text=f"I did not place the order. {message}",
            grounded=True,
            action_succeeded=False,
        )
    order = order_result.get("order")
    if (
        not isinstance(order, dict)
        or not order.get("id")
        or not order.get("status")
        or str(order.get("status")).upper() == "CANCELLED"
        or any(order.get(k) is None for k in ("restaurant_name", "total", "eta_minutes"))
    ):
        return ReplyResult(
            kind="order_status_unavailable",
            text="I could not read the answer to your order. It may have been placed: please check your order history before retrying.",
            grounded=False,
            action_succeeded=False if str((order or {}).get("status")).upper() == "CANCELLED" else None,
        )
    text = (
        f"Order placed! {order['id']} from {order['restaurant_name']}, "
        f"total {money(order['total'])}, arriving in about {order['eta_minutes']} minutes."
    )
    return ReplyResult(kind="order_placed", text=text, grounded=True, action_succeeded=True)


def order_cancelled(order_result: dict) -> ReplyResult:
    if _is_missing_or_invalid_ok(order_result):
        return unknown_outcome("cancel", reason="missing status from backend")
    if order_result["ok"] is False:
        code, message, _ = _error_parts(order_result)
        if _unproven(code):
            return unknown_outcome("cancel", reason=message)
        return ReplyResult(
            kind="cancel_refused",
            text=f"I could not cancel the order. {message}",
            grounded=True,
            action_succeeded=False,
        )
    order = order_result.get("order")
    if isinstance(order, dict) and order.get("id") and order.get("status") in ("CANCELLING", "CANCEL_REQUESTED"):
        return ReplyResult(
            kind="cancel_in_progress",
            text=f"Order {order['id']} is being cancelled. It is not cancelled yet; ask me again in a moment.",
            grounded=True,
            action_succeeded=None,
        )
    if (
        not isinstance(order, dict)
        or order.get("status") != "CANCELLED"
        or not order.get("id")
        or not order.get("restaurant_name")
    ):
        return ReplyResult(
            kind="cancel_unconfirmed",
            text="I could not confirm that the order was cancelled. Please check its status before trying again.",
            grounded=False,
            action_succeeded=False,
        )
    return ReplyResult(
        kind="order_cancelled",
        text=f"Order {order['id']} from {order['restaurant_name']} has been cancelled.",
        grounded=True,
        action_succeeded=True,
    )


def order_tracking(order_result: dict) -> ReplyResult:
    if not order_result.get("ok"):
        _, message, _ = _error_parts(order_result)
        return ReplyResult(
            kind="tracking_unavailable",
            text=f"I could not track that order. {message}",
            grounded=True,
            action_succeeded=False,
        )
    order = order_result.get("order")
    if (
        not isinstance(order, dict)
        or not order.get("id")
        or not order.get("status")
        or not order.get("restaurant_name")
    ):
        return ReplyResult(
            kind="tracking_unavailable",
            text="Tracking information was incomplete.",
            grounded=False,
            action_succeeded=False,
        )
    remaining = order.get("minutes_remaining")
    eta_note = (
        f" Estimated {remaining} minutes remaining."
        if isinstance(remaining, int) and not isinstance(remaining, bool) and order["status"] not in ("DELIVERED", "CANCELLED")
        else ""
    )
    return ReplyResult(
        kind="order_tracking",
        text=f"Order {order['id']} from {order['restaurant_name']} is currently {order['status']}.{eta_note}",
        grounded=True,
        action_succeeded=True,
    )


def restriction_refusal(error: dict) -> ReplyResult:
    message = str(error.get("message") or "This item conflicts with your dietary or allergy restrictions.")
    details = error.get("details") if isinstance(error.get("details"), dict) else {}
    alternatives = details.get("alternatives") if isinstance(details.get("alternatives"), list) else []
    text = f"Blocked for your safety: {message}"
    if alternatives:
        names = [f"{a['name']} ({money(a['price'])})" if "price" in a else str(a["name"]) for a in alternatives[:3] if isinstance(a, dict) and a.get("name")]
        if names:
            text += f" Safe alternatives: {', '.join(names)}."
    return ReplyResult(kind="restriction_refusal", text=text, grounded=True, action_succeeded=False)


def budget_refusal(error: dict) -> ReplyResult:
    code = str(error.get("code") or "OVER_BUDGET")
    details = error.get("details") if isinstance(error.get("details"), dict) else {}
    total = details.get("total")
    limit = details.get("limit") if code == "OVER_BUDGET" else details.get("default_budget")
    if isinstance(total, int) and isinstance(limit, int):
        label = "stated limit" if code == "OVER_BUDGET" else "default budget"
        text = f"Total {money(total)} is above your {label} of {money(limit)}. Nothing was changed or ordered."
    else:
        text = str(error.get("message") or "This total exceeds your budget limit. Nothing was ordered.")
    return ReplyResult(kind="budget_refusal", text=text, grounded=True, action_succeeded=False)


def _what_was_written(wrote: bool | None) -> str:
    """`wrote`: whether this message changed anything, from the record. None: the caller does not know, so neither do we."""
    if wrote is False:
        return "Nothing was changed or ordered by this message."
    return "Part of this message was already carried out." if wrote else "Please check your cart and your orders before trying again."


def provider_error(reason: str, *, wrote: bool | None = None) -> ReplyResult:
    safe_reason = redact_secrets(reason or "the model provider is unavailable")
    return ReplyResult(
        kind="provider_error",
        text=f"The AI assistant is temporarily unavailable ({safe_reason}). {_what_was_written(wrote)}",
        grounded=True,
        action_succeeded=False,
    )


def recoverable_failure(message: str | None = None, *, wrote: bool | None = None) -> ReplyResult:
    safe = redact_secrets(message) if message else "Something went wrong."
    return ReplyResult(
        kind="recoverable_failure",
        text=f"{safe} {_what_was_written(wrote)}",
        grounded=True,
        action_succeeded=False,
    )


def from_tool_result(tool_name: str, result: dict) -> ReplyResult:
    """Ground a deterministic reply strictly in an authoritative tool handler result."""
    if _is_missing_or_invalid_ok(result):
        if tool_name == "place_order":
            return unknown_outcome("order", reason="missing or unexpected response")
        if tool_name == "cancel_order":
            return unknown_outcome("cancel", reason="missing or unexpected response")
        if tool_name in ("apply_cart_changes", "change_cart", "add_to_cart", "update_cart_item", "replace_cart_item", "clear_cart"):
            return unknown_outcome("cart", reason="missing or unexpected response")
        return recoverable_failure("I could not read the answer.", wrote=False)  # a tool that only reads
    if tool_name == "view_cart":
        return cart_summary(result)
    if tool_name in ("apply_cart_changes", "change_cart"):
        # a planner's change_cart is only checked until it is committed; the batch tool itself has saved unless it says otherwise
        return cart_change_result(result, staged_unless_applied=tool_name == "change_cart")
    if tool_name in ("add_to_cart", "update_cart_item", "replace_cart_item", "clear_cart"):
        return cart_change_result(result)
    if tool_name == "preview_order":
        return preview_summary(result)
    if tool_name == "place_order":
        return order_placed(result)
    if tool_name == "cancel_order":
        return order_cancelled(result)
    if tool_name == "track_order":
        return order_tracking(result)
    if result["ok"] is False:
        code, message, details = _error_parts(result)
        if code in ("UNSAFE_DISH", "AVOIDED_FOOD"):
            return restriction_refusal({"code": code, "message": message, "details": details})
        return recoverable_failure(message, wrote=False)  # only tools that read come this far
    if result.get("applied") is False:
        return ReplyResult(
            kind="dry_run",
            text=f"{tool_name} ran as a dry run; no changes were saved.",
            grounded=True,
            action_succeeded=None,
        )
    return action_success(f"{tool_name} completed.")
