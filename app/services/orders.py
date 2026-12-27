"""Preview, placement, tracking, cancellation and the lifecycle simulator.

A confirmation id is random, belongs to one user, expires, is single use, and is bound to the cart
version plus a hash of everything the user was shown (items, prices, fees, address, profile).
`place` re-checks all of it inside one write transaction."""
from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid

from .. import db, rules
from ..config import settings
from ..errors import TwiggyError
from . import cart, catalog
from .users import restrictions_of

STATUSES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE = ("PLACED", "ACCEPTED", "PREPARING")


def _restrictions(user: dict, constraints: dict) -> rules.Restrictions:
    return restrictions_of(user).tightened(constraints.get("diet"), constraints.get("allergens"))


def _checked_cart(conn, user: dict, constraints: dict) -> dict:
    """The cart as it may be ordered right now, or a refusal."""
    view = cart.view_in(conn, user, _restrictions(user, constraints))
    if not view["items"]:
        raise TwiggyError("EMPTY_CART", "The cart is empty.", 409)
    if not view["restaurant"]["is_open"]:
        raise TwiggyError("RESTAURANT_CLOSED", f"{view['restaurant']['name']} is closed and is not taking orders.", 409)
    if view["restaurant"]["city"] != user["city"]:
        raise TwiggyError("OUT_OF_CITY", "The restaurant does not deliver to your city.", 409)
    unsafe = [i for i in view["items"] if not i["safe_for_you"]]
    if unsafe:
        raise TwiggyError("UNSAFE_DISH", "Remove unsafe items first: " + "; ".join(f"{i['name']} {', '.join(i['unsafe_reasons'])}" for i in unsafe) + ".",
                          409, dish_ids=[i["dish_id"] for i in unsafe])
    limit = constraints.get("max_total")
    if limit is not None and view["total"] > limit:
        raise TwiggyError("OVER_BUDGET", f"Total ₹{view['total']} is over the ₹{limit} limit you gave.", 409, total=view["total"], limit=limit)
    return view


def _snapshot(user: dict, view: dict) -> str:
    material = {
        "items": [(i["dish_id"], i["quantity"], i["unit_price"]) for i in view["items"]],
        "total": view["total"], "restaurant": view["restaurant"]["id"],
        "address": [user["address"], user["lat"], user["lng"], user["city"]],
        "profile": [user["diet"], sorted(user["allergens"]), user["default_budget"]],
    }
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


def _new_confirmation(conn, user: dict, view: dict, kind: str, constraints: dict, parent: str | None = None) -> tuple[str, float]:
    confirmation_id = ("cnf_" if kind == "preview" else "rcf_") + secrets.token_urlsafe(24)
    expires = time.time() + settings.confirmation_ttl_seconds
    conn.execute("INSERT INTO confirmations VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                 (confirmation_id, user["id"], kind, parent, view["version"], _snapshot(user, view), view["total"],
                  json.dumps(constraints), expires))
    return confirmation_id, expires


def _needs_reconfirmation(user: dict, total: int) -> list[str]:
    reasons = []
    if total > settings.high_value_threshold:
        reasons.append(f"the total ₹{total} is above ₹{settings.high_value_threshold}")
    if total > user["default_budget"]:
        reasons.append(f"the total ₹{total} is above your default budget of ₹{user['default_budget']}")
    return reasons


def preview(user: dict, *, max_total: int | None = None, accept_over_budget: bool = False,
            diet: str | None = None, exclude_allergens: list[str] | None = None) -> dict:
    constraints = {"max_total": max_total, "diet": diet, "allergens": rules.normalize_allergens(exclude_allergens)}
    with db.write() as conn:
        view = _checked_cart(conn, user, constraints)
        if view["total"] > user["default_budget"] and not accept_over_budget:
            raise TwiggyError(
                "OVER_DEFAULT_BUDGET",
                f"Total ₹{view['total']} is over your default budget of ₹{user['default_budget']}. Tell the user; only if they agree, "
                "call preview_order again with accept_over_budget=true.", 409, total=view["total"], default_budget=user["default_budget"])
        confirmation_id, expires = _new_confirmation(conn, user, view, "preview", constraints)
    reasons = _needs_reconfirmation(user, view["total"])
    return {
        "confirmation_id": confirmation_id, "expires_in_seconds": int(expires - time.time()), "cart": view,
        "delivery_address": user["address"], "needs_reconfirmation": bool(reasons), "reconfirmation_reasons": reasons,
        "next_step": "Show this preview to the user and call place_order only after they explicitly say yes.",
    }


def place(user: dict, confirmation_id: str, reconfirmation_id: str | None = None) -> dict:
    """Place the order. Raises RECONFIRMATION_REQUIRED (with a second id) for high-value or over-budget carts."""
    invalid = TwiggyError("INVALID_CONFIRMATION", "Unknown confirmation id. Call preview_order and use the id it returns.", 409)
    pending: TwiggyError | None = None
    with db.write() as conn:
        first = conn.execute("SELECT * FROM confirmations WHERE id = ? AND user_id = ? AND kind = 'preview'",
                             (confirmation_id, user["id"])).fetchone()
        if not first:
            raise invalid
        if "group_id" in json.loads(first["constraints"]):  # a group preview is confirmed on its group only
            raise invalid
        if first["used_at"] is not None:
            order = conn.execute("SELECT id FROM orders WHERE confirmation_id = ?", (confirmation_id,)).fetchone()
            raise TwiggyError("CONFIRMATION_ALREADY_USED", "This confirmation was already used.", 409,
                              order_id=order["id"] if order else None)
        if first["expires_at"] < time.time():
            raise TwiggyError("CONFIRMATION_EXPIRED", "The confirmation expired. Call preview_order again.", 409)
        constraints = json.loads(first["constraints"])
        view = _checked_cart(conn, user, constraints)
        if view["version"] != first["cart_version"] or _snapshot(user, view) != first["snapshot"]:
            raise TwiggyError("CART_CHANGED", "The cart, price, address or profile changed since the preview. Call preview_order again.", 409)

        reasons = _needs_reconfirmation(user, view["total"])
        second = None
        if reasons:
            if reconfirmation_id:
                second = conn.execute(
                    "SELECT * FROM confirmations WHERE id = ? AND user_id = ? AND kind = 'reconfirm' AND parent_id = ? AND used_at IS NULL",
                    (reconfirmation_id, user["id"], confirmation_id)).fetchone()
                if not second or second["expires_at"] < time.time():
                    raise TwiggyError("INVALID_RECONFIRMATION", "The reconfirmation id is not valid for this order.", 409)
            else:
                new_id, _ = _new_confirmation(conn, user, view, "reconfirm", constraints, parent=confirmation_id)
                pending = TwiggyError(
                    "RECONFIRMATION_REQUIRED",
                    f"Not placed yet: {' and '.join(reasons)}. Ask the user to confirm ₹{view['total']} again; only if they say yes, "
                    "call place_order with both confirmation_id and reconfirmation_id.", 409,
                    reconfirmation_id=new_id, total=view["total"], reasons=reasons)
                pending.committed = True
        if not pending:
            order = _insert_order(conn, user, view, confirmation_id)
            conn.execute("UPDATE confirmations SET used_at = ? WHERE id IN (?, ?)",
                         (time.time(), confirmation_id, second["id"] if second else None))
            cart.clear_in(conn, user["id"])
    if pending:
        raise pending  # raised outside the transaction so the reconfirmation row is committed
    return order


def _insert_order(conn, user: dict, view: dict, confirmation_id: str) -> dict:
    order_id = "ord_" + uuid.uuid4().hex[:16]
    now = time.time()
    keys = ("dish_id", "name", "quantity", "unit_price", "line_total", "veg_type", "allergens")
    items = [{k: i[k] for k in keys} for i in view["items"]]
    prep = max(conn.execute("SELECT prep_minutes FROM dishes WHERE id = ?", (i["dish_id"],)).fetchone()[0] for i in items)
    conn.execute(
        "INSERT INTO orders VALUES (?,?,?,?,'PLACED',?,?,?,?,?,?,?,?,?,?,NULL)",
        (order_id, user["id"], view["restaurant"]["id"], confirmation_id, json.dumps(items), view["subtotal"], view["delivery_fee"],
         view["platform_fee"], view["gst"], view["total"], prep, view["eta_minutes"], f"{user['address']}, {user['city']}", now))
    conn.execute("INSERT INTO order_events VALUES (?, 'PLACED', ?)", (order_id, now))
    return _order_view(conn, order_id)


# --- lifecycle simulator ----------------------------------------------------
def _schedule(row) -> list[tuple[str, float]]:
    """Real-time instants of each status for one order."""
    step = 60.0 / max(settings.sim_speed, 0.001)
    prep, eta = row["prep_minutes"], row["eta_minutes"]
    offsets = (0, 1, 2, max(prep, 3), max(eta, max(prep, 3) + 1))
    return [(status, row["placed_at"] + minutes * step) for status, minutes in zip(STATUSES, offsets)]


def _advance(conn, row, now: float) -> None:
    if row["status"] in ("DELIVERED", "CANCELLED"):
        return
    status = row["status"]
    for name, at in _schedule(row)[STATUSES.index(status) + 1:]:
        if at > now:
            break
        conn.execute("INSERT OR IGNORE INTO order_events VALUES (?,?,?)", (row["id"], name, at))
        status = name
    if status != row["status"]:
        conn.execute("UPDATE orders SET status = ? WHERE id = ?", (status, row["id"]))


def tick(now: float | None = None) -> None:
    with db.write() as conn:
        for row in conn.execute("SELECT * FROM orders WHERE status NOT IN ('DELIVERED','CANCELLED')").fetchall():
            _advance(conn, row, now or time.time())


def _order_view(conn, order_id: str) -> dict:
    row = conn.execute("SELECT o.*, r.name restaurant_name FROM orders o JOIN restaurants r ON r.id = o.restaurant_id WHERE o.id = ?",
                       (order_id,)).fetchone()
    events = conn.execute("SELECT status, at FROM order_events WHERE order_id = ? ORDER BY at", (order_id,)).fetchall()
    out = {k: row[k] for k in ("id", "status", "restaurant_id", "restaurant_name", "subtotal", "delivery_fee", "platform_fee",
                               "gst", "total", "eta_minutes", "address", "placed_at", "cancel_reason")}
    out["items"] = json.loads(row["items"])
    out["timeline"] = [{"status": e["status"], "at": e["at"]} for e in events]
    out["cancellable"] = row["status"] in CANCELLABLE
    elapsed = (time.time() - row["placed_at"]) * settings.sim_speed / 60
    out["minutes_remaining"] = 0 if row["status"] in ("DELIVERED", "CANCELLED") else max(0, round(row["eta_minutes"] - elapsed))
    return out


def _owned(conn, user: dict, order_id: str):
    row = conn.execute("SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user["id"])).fetchone()
    if not row:
        raise TwiggyError("ORDER_NOT_FOUND", "No such order.", 404)  # identical for another user's order
    return row


def get(user: dict, order_id: str) -> dict:
    with db.write() as conn:
        _advance(conn, _owned(conn, user, order_id), time.time())
        return _order_view(conn, order_id)


def history(user: dict, limit: int = 20) -> list[dict]:
    with db.write() as conn:
        rows = conn.execute("SELECT * FROM orders WHERE user_id = ? ORDER BY placed_at DESC, id LIMIT ?", (user["id"], limit)).fetchall()
        for row in rows:
            _advance(conn, row, time.time())
        return [_order_view(conn, r["id"]) for r in rows]


def cancel(user: dict, order_id: str, reason: str = "") -> dict:
    with db.write() as conn:
        _advance(conn, _owned(conn, user, order_id), time.time())
        row = _owned(conn, user, order_id)
        if row["status"] not in CANCELLABLE:
            raise TwiggyError("NOT_CANCELLABLE", f"An order that is {row['status']} cannot be cancelled.", 409, order_status=row["status"])
        conn.execute("UPDATE orders SET status = 'CANCELLED', cancel_reason = ? WHERE id = ?", (reason[:200], order_id))
        conn.execute("INSERT INTO order_events VALUES (?, 'CANCELLED', ?)", (order_id, time.time()))
        return _order_view(conn, order_id)
