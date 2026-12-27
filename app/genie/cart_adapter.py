"""Canonical deterministic cart-operation adapter for Stage 0 `apply_cart_changes` (P1-11).

Reference contract: integrated Stage 0 commit `9bece30` (`app/mcp_server.py`, `app/schemas.py`,
and `app/services/cart.py::apply_batch`).

Translates validated IntentFrame / FSM cart operations into ONE atomic `apply_cart_changes`
tool payload. Never trusts a contradicting model-supplied dish_id over item_name, never uses
unsafe substring matching, supports partial removals, and never splits a batch into multiple
separate commits.

NOTE: This adapter is integrated only into the dormant FSM effect interface. It has NO live
caller in `app/genie/agent.py` until the FSM completes its separate activation review.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from .intent_frame import CartOperation

MAX_BATCH_OPS = 20
MAX_QTY = 20
CANONICAL_TOOL_NAME = "apply_cart_changes"
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _norm_text(value: str) -> str:
    return " ".join(str(value).strip().lower().split())


def _tokens(value: str) -> set[str]:
    return set(_TOKEN_RE.findall(_norm_text(value)))


@dataclass(frozen=True)
class CartTranslationResult:
    ok: bool
    tool_name: str | None = None
    arguments: dict[str, Any] | None = None
    needs_clarification: bool = False
    error_code: str | None = None
    error_message: str | None = None


def _fail(code: str, message: str, *, clarify: bool = True) -> CartTranslationResult:
    return CartTranslationResult(
        ok=False,
        needs_clarification=clarify,
        error_code=code,
        error_message=message,
    )


def _op_to_dict(op: CartOperation | dict[str, Any] | tuple[tuple[str, Any], ...]) -> dict[str, Any]:
    if isinstance(op, CartOperation):
        return op.model_dump(exclude_none=True)
    if isinstance(op, dict):
        return dict(op)
    return dict(op)


def _resolve_dish(
    *,
    dish_id: str | None,
    item_name: str | None,
    candidates: list[dict[str, Any]],
    label: str,
) -> tuple[str | None, CartTranslationResult | None]:
    """Validate model-supplied dish_id and/or resolve item_name against authoritative rows.

    - If both `dish_id` and `item_name` are supplied, they must agree (no silent override).
    - Name matching uses exact normalized match first, then whole-word token containment
      (never raw substring matching, so e.g. 'tea' never matches 'Steamed Momos').
    """
    by_id = {str(d.get("dish_id") or d.get("id")): d for d in candidates if d.get("dish_id") or d.get("id")}
    if dish_id:
        did = str(dish_id).strip()
        row = by_id.get(did)
        if row is None:
            return None, _fail("UNKNOWN_DISH_ID", f"{label} dish_id '{did}' was not found in authoritative menu/cart data.")
        if item_name and str(item_name).strip():
            actual_name = str(row.get("name") or "")
            needle = _norm_text(item_name)
            actual_norm = _norm_text(actual_name)
            needle_tokens = _tokens(item_name)
            if needle != actual_norm and not (needle_tokens and needle_tokens <= _tokens(actual_name)):
                return None, _fail(
                    "DISH_ID_NAME_MISMATCH",
                    f"{label} dish_id '{did}' ('{actual_name}') contradicts item_name '{item_name}'; please clarify.",
                )
        return did, None
    if not item_name or not str(item_name).strip():
        return None, _fail("MISSING_TARGET", f"Missing {label} dish reference.")
    needle = _norm_text(item_name)
    exact = [d for d in candidates if _norm_text(str(d.get("name") or "")) == needle]
    if len(exact) == 1:
        return str(exact[0].get("dish_id") or exact[0].get("id")), None
    if len(exact) > 1:
        return None, _fail("AMBIGUOUS_ITEM", f"Multiple dishes match '{item_name}'; please clarify which one.")
    needle_tokens = _tokens(item_name)
    if needle_tokens:
        word_matches = [d for d in candidates if needle_tokens <= _tokens(str(d.get("name") or ""))]
        if len(word_matches) == 1:
            return str(word_matches[0].get("dish_id") or word_matches[0].get("id")), None
        if len(word_matches) > 1:
            return None, _fail("AMBIGUOUS_ITEM", f"Multiple dishes match '{item_name}'; please clarify which one.")
    return None, _fail("ITEM_NOT_FOUND", f"Could not find '{item_name}' in authoritative menu/cart data.")


def translate_cart_operations(
    operations: Iterable[CartOperation | dict[str, Any] | tuple[tuple[str, Any], ...]],
    *,
    cart_view: dict[str, Any],
    menu_dishes: list[dict[str, Any]] | None = None,
    expected_version: int | None = None,
    max_total: int | None = None,
    dry_run: bool = False,
    require_diet: str | None = None,
    exclude_allergens: list[str] | None = None,
) -> CartTranslationResult:
    """Translate FSM/IntentFrame cart operations into a canonical `apply_cart_changes` call."""
    if not isinstance(cart_view, dict) or not isinstance(cart_view.get("version"), int) or isinstance(cart_view.get("version"), bool):
        return _fail("MISSING_CART_VERSION", "Authoritative cart view with integer version is required.", clarify=False)

    cart_version = cart_view["version"]
    if expected_version is None:
        resolved_version = cart_version
    else:
        if not isinstance(expected_version, int) or isinstance(expected_version, bool) or expected_version < 0:
            return _fail("INVALID_EXPECTED_VERSION", "expected_version must be a non-negative integer.", clarify=False)
        if expected_version != cart_version:
            return _fail("CART_CHANGED", "Cart version changed; refresh the cart before applying changes.", clarify=False)
        resolved_version = expected_version

    cart_items = list(cart_view.get("items") or [])
    cart_qty_by_id = {
        str(i["dish_id"]): int(i["quantity"])
        for i in cart_items
        if isinstance(i, dict)
        and i.get("dish_id")
        and isinstance(i.get("quantity"), int)
        and not isinstance(i.get("quantity"), bool)
    }
    menu_pool = list(menu_dishes or [])
    combined_pool = list(menu_pool) if menu_pool else list(cart_items)
    # Ensure cart items are resolvable even when caller only passes a menu list for another action
    seen_pool_ids = {str(d.get("dish_id") or d.get("id")) for d in combined_pool}
    for ci in cart_items:
        cid = str(ci.get("dish_id") or "")
        if cid and cid not in seen_pool_ids:
            combined_pool.append(ci)
            seen_pool_ids.add(cid)

    raw_ops = [_op_to_dict(o) for o in operations]
    if not raw_ops:
        return _fail("EMPTY_OPERATIONS", "No cart operations to apply.")

    batch_ops: list[dict[str, Any]] = []
    seen_dish_ids: set[str] = set()

    for op in raw_ops:
        action = op.get("action")
        if op.get("is_ambiguous"):
            return _fail("AMBIGUOUS_OPERATION", "One or more cart operations are ambiguous; please clarify.")
        if op.get("quantity_missing"):
            return _fail("MISSING_QUANTITY", "Please clarify how many you would like to add.")

        if action == "clear":
            if not cart_items:
                return _fail("EMPTY_CART", "Your cart is already empty.", clarify=False)
            if len(cart_items) > MAX_BATCH_OPS:
                return _fail(
                    "UNSUPPORTED_BATCH_SIZE",
                    f"Cannot atomically clear {len(cart_items)} items (limit is {MAX_BATCH_OPS}).",
                    clarify=False,
                )
            for ci in cart_items:
                cid = str(ci["dish_id"])
                if cid in seen_dish_ids:
                    return _fail("DUPLICATE_DISH_IN_BATCH", f"Dish '{cid}' appears more than once in the batch.")
                seen_dish_ids.add(cid)
                batch_ops.append({"action": "remove", "dish_id": cid})
            continue

        if action == "add":
            did, err = _resolve_dish(
                dish_id=op.get("dish_id"),
                item_name=op.get("item_name"),
                candidates=combined_pool,
                label="target",
            )
            if err:
                return err
            assert did is not None
            qty = op.get("quantity")
            delta = op.get("relative_delta")
            if qty is not None and delta is not None:
                if (
                    not isinstance(qty, int)
                    or isinstance(qty, bool)
                    or not isinstance(delta, int)
                    or isinstance(delta, bool)
                    or qty != delta
                ):
                    return _fail("INVALID_QUANTITY", "Conflicting quantity and relative_delta on add operation.")
            elif qty is None and delta is not None:
                if not isinstance(delta, int) or isinstance(delta, bool) or delta <= 0:
                    return _fail("INVALID_QUANTITY", "Relative add delta must be a positive integer.")
                qty = delta
            if not isinstance(qty, int) or isinstance(qty, bool) or not (1 <= qty <= MAX_QTY):
                return _fail("INVALID_QUANTITY", f"add quantity_to_add must be an integer between 1 and {MAX_QTY}.")
            if did in seen_dish_ids:
                return _fail("DUPLICATE_DISH_IN_BATCH", f"Dish '{did}' appears more than once in the batch.")
            seen_dish_ids.add(did)
            batch_ops.append({"action": "add", "dish_id": did, "quantity_to_add": qty})
            continue

        if action == "set":
            did, err = _resolve_dish(
                dish_id=op.get("dish_id"),
                item_name=op.get("item_name"),
                candidates=cart_items or combined_pool,
                label="target",
            )
            if err:
                # If the dish is known on the menu but not in the cart, report ITEM_NOT_IN_CART clearly.
                if err.error_code in ("UNKNOWN_DISH_ID", "ITEM_NOT_FOUND") and menu_pool:
                    m_did, m_err = _resolve_dish(
                        dish_id=op.get("dish_id"),
                        item_name=op.get("item_name"),
                        candidates=menu_pool,
                        label="target",
                    )
                    if m_err is None and m_did is not None and m_did not in cart_qty_by_id:
                        return _fail("ITEM_NOT_IN_CART", "Cannot set quantity for an item that is not in the cart.")
                return err
            assert did is not None
            if did not in cart_qty_by_id:
                return _fail("ITEM_NOT_IN_CART", "Cannot set quantity for an item that is not in the cart.")
            qty = op.get("quantity")
            delta = op.get("relative_delta")
            if qty is not None and delta is not None:
                if (
                    not isinstance(qty, int)
                    or isinstance(qty, bool)
                    or not isinstance(delta, int)
                    or isinstance(delta, bool)
                    or delta == 0
                    or cart_qty_by_id[did] + delta != qty
                ):
                    return _fail("INVALID_QUANTITY", "Conflicting quantity and relative_delta on set operation.")
            elif qty is None and delta is not None:
                if not isinstance(delta, int) or isinstance(delta, bool) or delta == 0:
                    return _fail("INVALID_QUANTITY", "relative_delta must be a non-zero integer.")
                qty = cart_qty_by_id[did] + delta
            if not isinstance(qty, int) or isinstance(qty, bool) or not (0 <= qty <= MAX_QTY):
                return _fail("INVALID_QUANTITY", f"set total_quantity must be an integer between 0 and {MAX_QTY}.")
            if did in seen_dish_ids:
                return _fail("DUPLICATE_DISH_IN_BATCH", f"Dish '{did}' appears more than once in the batch.")
            seen_dish_ids.add(did)
            if qty == 0:
                batch_ops.append({"action": "remove", "dish_id": did})
            else:
                batch_ops.append({"action": "set_total", "dish_id": did, "total_quantity": qty})
            continue

        if action == "remove":
            did, err = _resolve_dish(
                dish_id=op.get("dish_id"),
                item_name=op.get("item_name"),
                candidates=cart_items,
                label="remove target",
            )
            if err:
                return err
            assert did is not None
            if did not in cart_qty_by_id:
                return _fail("ITEM_NOT_IN_CART", "That dish is not in your cart.")
            held_qty = cart_qty_by_id[did]
            if did in seen_dish_ids:
                return _fail("DUPLICATE_DISH_IN_BATCH", f"Dish '{did}' appears more than once in the batch.")
            qty = op.get("quantity")
            delta = op.get("relative_delta")
            if qty is not None and delta is not None:
                if (
                    not isinstance(qty, int)
                    or isinstance(qty, bool)
                    or not isinstance(delta, int)
                    or isinstance(delta, bool)
                    or delta != -qty
                ):
                    return _fail("INVALID_QUANTITY", "Conflicting quantity and relative_delta on remove operation.")
            if qty is not None:
                if not isinstance(qty, int) or isinstance(qty, bool) or not (1 <= qty <= MAX_QTY):
                    return _fail("INVALID_QUANTITY", f"remove quantity must be an integer between 1 and {MAX_QTY}.")
                if qty > held_qty:
                    return _fail(
                        "INVALID_QUANTITY",
                        f"Cannot remove {qty}; only {held_qty} in cart. Please clarify.",
                    )
                remaining = held_qty - qty
                seen_dish_ids.add(did)
                if remaining == 0:
                    batch_ops.append({"action": "remove", "dish_id": did})
                else:
                    batch_ops.append({"action": "set_total", "dish_id": did, "total_quantity": remaining})
            elif delta is not None:
                if not isinstance(delta, int) or isinstance(delta, bool) or delta >= 0:
                    return _fail("INVALID_QUANTITY", "remove relative_delta must be a negative integer.")
                remaining = held_qty + delta
                if remaining < 0:
                    return _fail(
                        "INVALID_QUANTITY",
                        f"Cannot remove {abs(delta)}; only {held_qty} in cart. Please clarify.",
                    )
                seen_dish_ids.add(did)
                if remaining == 0:
                    batch_ops.append({"action": "remove", "dish_id": did})
                else:
                    batch_ops.append({"action": "set_total", "dish_id": did, "total_quantity": remaining})
            else:
                seen_dish_ids.add(did)
                batch_ops.append({"action": "remove", "dish_id": did})
            continue

        if action == "replace":
            old_id, err_old = _resolve_dish(
                dish_id=op.get("dish_id"),
                item_name=op.get("item_name"),
                candidates=cart_items,
                label="old",
            )
            if err_old:
                return err_old
            new_id, err_new = _resolve_dish(
                dish_id=op.get("replacement_dish_id"),
                item_name=op.get("replacement_item_name"),
                candidates=menu_pool or combined_pool,
                label="replacement",
            )
            if err_new:
                return err_new
            assert old_id is not None and new_id is not None
            if old_id == new_id:
                return _fail("NO_OP_REPLACE", f"Dish '{old_id}' is already in the cart; nothing to replace.")
            if old_id in seen_dish_ids or new_id in seen_dish_ids:
                dup_id = old_id if old_id in seen_dish_ids else new_id
                return _fail("DUPLICATE_DISH_IN_BATCH", f"Dish '{dup_id}' appears more than once in the batch.")
            seen_dish_ids.add(old_id)
            seen_dish_ids.add(new_id)
            batch_ops.append({"action": "replace", "dish_id": old_id, "new_dish_id": new_id})
            continue

        return _fail("UNSUPPORTED_ACTION", f"Unsupported cart action '{action}'.", clarify=False)

    if len(batch_ops) > MAX_BATCH_OPS:
        return _fail(
            "UNSUPPORTED_BATCH_SIZE",
            f"Batch has {len(batch_ops)} operations, exceeding the atomic limit of {MAX_BATCH_OPS}.",
            clarify=False,
        )

    arguments: dict[str, Any] = {
        "operations": batch_ops,
        "expected_version": resolved_version,
        "dry_run": bool(dry_run),
    }
    if max_total is not None:
        if not isinstance(max_total, int) or isinstance(max_total, bool) or max_total <= 0:
            return _fail("INVALID_MAX_TOTAL", "max_total must be a positive integer.", clarify=False)
        arguments["max_total"] = max_total
    if require_diet is not None:
        arguments["require_diet"] = require_diet
    if exclude_allergens is not None:
        arguments["exclude_allergens"] = list(exclude_allergens)

    return CartTranslationResult(ok=True, tool_name=CANONICAL_TOOL_NAME, arguments=arguments)


def translate_fsm_effect(
    effect_args: dict[str, Any],
    *,
    cart_view: dict[str, Any],
    menu_dishes: list[dict[str, Any]] | None = None,
) -> CartTranslationResult:
    """Dormant FSM effect interface adapter for `CALL_TOOL(apply_cart_changes, ...)`.

    Converts the FSM's tuple/dict `operations` payload into a validated canonical Stage 0
    `apply_cart_changes` request bound to the authoritative cart version. Not wired to any
    live caller in `app/genie/agent.py`.
    """
    return translate_cart_operations(
        effect_args.get("operations") or (),
        cart_view=cart_view,
        menu_dishes=menu_dishes,
        expected_version=effect_args.get("expected_version"),
        max_total=effect_args.get("max_total"),
        dry_run=bool(effect_args.get("dry_run", False)),
        require_diet=effect_args.get("require_diet"),
        exclude_allergens=effect_args.get("exclude_allergens"),
    )
