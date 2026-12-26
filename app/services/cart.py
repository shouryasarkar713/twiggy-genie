"""The persistent per-user cart. Every mutation is one transaction and bumps the cart version."""
from __future__ import annotations

from .. import db, pricing, rules
from ..errors import TwiggyError
from . import catalog
from .users import restrictions_of

MAX_QUANTITY = 20


def _ensure(conn, user_id: str):
    conn.execute("INSERT OR IGNORE INTO carts (user_id) VALUES (?)", (user_id,))
    return conn.execute("SELECT * FROM carts WHERE user_id = ?", (user_id,)).fetchone()


def lines(conn, user_id: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM cart_items WHERE user_id = ? ORDER BY seq", (user_id,)).fetchall()
    return [{"dish": catalog.get_dish(conn, r["dish_id"]), "quantity": r["quantity"]} for r in rows]


def view_in(conn, user: dict, restrictions: rules.Restrictions | None = None) -> dict:
    restrictions = restrictions or restrictions_of(user)
    cart = conn.execute("SELECT * FROM carts WHERE user_id = ?", (user["id"],)).fetchone()
    items = lines(conn, user["id"])
    out = {"version": cart["version"] if cart else 0, "restaurant": None, "items": [], "subtotal": 0, "delivery_fee": 0,
           "platform_fee": 0, "gst": 0, "total": 0, "eta_minutes": 0, "default_budget": user["default_budget"], "warnings": []}
    if not items:
        return out
    row = catalog.get_restaurant_row(conn, cart["restaurant_id"])
    quoted = pricing.quote([(i["dish"]["price"], i["quantity"], i["dish"]["prep_minutes"]) for i in items], catalog.distance_for(user, row))
    quoted.pop("prep_minutes")
    out.update(quoted)
    out["restaurant"] = catalog.restaurant_view(user, row)
    for item in items:
        dish, qty = item["dish"], item["quantity"]
        reasons = rules.violations(dish, restrictions)
        out["items"].append({
            "dish_id": dish["id"], "name": dish["name"], "quantity": qty, "unit_price": dish["price"], "line_total": dish["price"] * qty,
            "veg_type": dish["veg_type"], "jain_friendly": dish["jain_friendly"], "spice_level": dish["spice_level"],
            "allergens": dish["allergens"], "safe_for_you": not reasons, "unsafe_reasons": reasons,
        })
        if reasons:
            out["warnings"].append(f"{dish['name']} must be removed before ordering: {'; '.join(reasons)}.")
    if not out["restaurant"]["is_open"]:
        out["warnings"].append(f"{out['restaurant']['name']} is closed and cannot take this order right now.")
    if out["total"] > user["default_budget"]:
        out["warnings"].append(f"Total ₹{out['total']} is above your default budget of ₹{user['default_budget']}.")
    return out


def view(user: dict) -> dict:
    with db.read() as conn:
        return view_in(conn, user)


def _check_quantity(quantity: int, minimum: int = 1) -> None:
    if not isinstance(quantity, int) or isinstance(quantity, bool) or not minimum <= quantity <= MAX_QUANTITY:
        raise TwiggyError("INVALID_QUANTITY", f"quantity must be a whole number from {minimum} to {MAX_QUANTITY}.", 422)


def _assert_allowed(user: dict, dish: dict, restrictions: rules.Restrictions, conn, restaurant) -> None:
    reasons = rules.violations(dish, restrictions)
    if not reasons:
        return
    km = catalog.distance_for(user, restaurant)
    safe = [catalog.dish_view(d, restrictions, km) for d in catalog.load_dishes(conn, "r.id = ?", (restaurant["id"],))
            if not rules.violations(d, restrictions)]
    safe.sort(key=lambda d: (abs(d["price"] - dish["price"]), -d["rating"]))
    seen: set[str] = set()
    alternatives = [{"dish_id": d["id"], "name": d["name"], "price": d["price"]} for d in safe
                    if not (d["name"] in seen or seen.add(d["name"]))][:3]
    raise TwiggyError("UNSAFE_DISH", f"{dish['name']} was not added: it {'; '.join(reasons)}.", 409,
                      reasons=reasons, alternatives=alternatives)


def add(user: dict, dish_id: str, quantity: int = 1, *, restrictions: rules.Restrictions | None = None,
        replace_other_restaurant: bool = False) -> dict:
    _check_quantity(quantity)
    restrictions = restrictions or restrictions_of(user)
    with db.write() as conn:
        dish = catalog.get_dish(conn, dish_id)
        restaurant = catalog.get_restaurant_row(conn, dish["restaurant_id"])
        if not catalog.open_now(restaurant):
            raise TwiggyError("RESTAURANT_CLOSED", f"{restaurant['name']} is closed and is not taking orders.", 409)
        if restaurant["city"] != user["city"]:
            raise TwiggyError("OUT_OF_CITY", f"{restaurant['name']} is in {restaurant['city']}; your address is in {user['city']}.", 409)
        _assert_allowed(user, dish, restrictions, conn, restaurant)
        cart = _ensure(conn, user["id"])
        current = cart["restaurant_id"]
        has_items = conn.execute("SELECT 1 FROM cart_items WHERE user_id = ? LIMIT 1", (user["id"],)).fetchone()
        if has_items and current != restaurant["id"]:
            if not replace_other_restaurant:
                name = catalog.get_restaurant_row(conn, current)["name"]
                raise TwiggyError("DIFFERENT_RESTAURANT", f"Your cart has items from {name}. Replace it to order from {restaurant['name']}.", 409,
                                  current_restaurant=name)
            conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
        existing = conn.execute("SELECT quantity FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], dish_id)).fetchone()
        total_qty = quantity + (existing["quantity"] if existing else 0)
        _check_quantity(total_qty)
        seq = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM cart_items WHERE user_id = ?", (user["id"],)).fetchone()[0]
        conn.execute("INSERT INTO cart_items VALUES (?,?,?,?) ON CONFLICT (user_id, dish_id) DO UPDATE SET quantity = excluded.quantity",
                     (user["id"], dish_id, total_qty, seq))
        conn.execute("UPDATE carts SET restaurant_id = ?, version = version + 1 WHERE user_id = ?", (restaurant["id"], user["id"]))
        return view_in(conn, user, restrictions)


def replace(user: dict, old_dish_id: str, new_dish_id: str, *, restrictions: rules.Restrictions | None = None) -> dict:
    """Swap one line for another dish, keeping its quantity, in a single transaction. A failure changes nothing,
    and asking again once it is done changes nothing."""
    restrictions = restrictions or restrictions_of(user)
    with db.write() as conn:
        _ensure(conn, user["id"])
        held = {r["dish_id"]: r for r in conn.execute("SELECT * FROM cart_items WHERE user_id = ?", (user["id"],))}
        old = held.get(old_dish_id)
        if not old:
            if new_dish_id in held:
                return view_in(conn, user, restrictions)
            raise TwiggyError("NOT_IN_CART", "That dish is not in your cart.", 404)
        if new_dish_id == old_dish_id:
            return view_in(conn, user, restrictions)
        dish = catalog.get_dish(conn, new_dish_id)
        restaurant = catalog.get_restaurant_row(conn, dish["restaurant_id"])
        if not catalog.open_now(restaurant):
            raise TwiggyError("RESTAURANT_CLOSED", f"{restaurant['name']} is closed and is not taking orders.", 409)
        if restaurant["city"] != user["city"]:
            raise TwiggyError("OUT_OF_CITY", f"{restaurant['name']} is in {restaurant['city']}; your address is in {user['city']}.", 409)
        _assert_allowed(user, dish, restrictions, conn, restaurant)
        current = conn.execute("SELECT restaurant_id FROM carts WHERE user_id = ?", (user["id"],)).fetchone()[0]
        if current != restaurant["id"] and len(held) > 1:
            raise TwiggyError("DIFFERENT_RESTAURANT", "The replacement is from another restaurant and your cart holds other "
                                                      "dishes, so nothing was changed.", 409)
        quantity = old["quantity"] + (held[new_dish_id]["quantity"] if new_dish_id in held else 0)
        _check_quantity(quantity)
        conn.execute("DELETE FROM cart_items WHERE user_id = ? AND dish_id IN (?, ?)", (user["id"], old_dish_id, new_dish_id))
        conn.execute("INSERT INTO cart_items VALUES (?,?,?,?)", (user["id"], new_dish_id, quantity, old["seq"]))
        conn.execute("UPDATE carts SET restaurant_id = ?, version = version + 1 WHERE user_id = ?", (restaurant["id"], user["id"]))
        return view_in(conn, user, restrictions)


def set_quantity(user: dict, dish_id: str, quantity: int, *, restrictions: rules.Restrictions | None = None) -> dict:
    """Set an existing line to `quantity`; 0 removes it."""
    _check_quantity(quantity, 0)
    with db.write() as conn:
        _ensure(conn, user["id"])
        if not conn.execute("SELECT 1 FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], dish_id)).fetchone():
            raise TwiggyError("NOT_IN_CART", "That dish is not in your cart.", 404)
        if quantity == 0:
            conn.execute("DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], dish_id))
            remaining = conn.execute("SELECT 1 FROM cart_items WHERE user_id = ? LIMIT 1", (user["id"],)).fetchone()
            if not remaining:
                conn.execute("UPDATE carts SET restaurant_id = NULL WHERE user_id = ?", (user["id"],))
        else:
            # Raising a quantity is adding food: it must pass the current rules again.
            reasons = rules.violations(catalog.get_dish(conn, dish_id), restrictions or restrictions_of(user))
            if reasons:
                raise TwiggyError("UNSAFE_DISH", f"Quantity not changed: this dish {'; '.join(reasons)}.", 409, reasons=reasons)
            conn.execute("UPDATE cart_items SET quantity = ? WHERE user_id = ? AND dish_id = ?", (quantity, user["id"], dish_id))
        conn.execute("UPDATE carts SET version = version + 1 WHERE user_id = ?", (user["id"],))
        return view_in(conn, user, restrictions)


def apply_ops(user: dict, ops: list[dict], *, restrictions: rules.Restrictions | None = None,
              max_total: int | None = None) -> dict:
    """Set several lines' quantities as one change: all of them, or none.

    Each op is ``{"dish_id": str, "quantity": int}`` (0 removes the line). Every op is checked against the same
    cart and restrictions inside one transaction, and so is the total that would result.
    """
    if not ops:
        return view(user)
    restrictions = restrictions or restrictions_of(user)
    for op in ops:
        _check_quantity(op["quantity"], 0)
    if len({op["dish_id"] for op in ops}) != len(ops):
        raise TwiggyError("CONFLICTING_CHANGES", "The same dish was changed twice, so nothing was changed.", 422)
    with db.write() as conn:
        _ensure(conn, user["id"])
        before = view_in(conn, user, restrictions)
        for op in ops:
            dish_id, quantity = op["dish_id"], op["quantity"]
            existing = conn.execute("SELECT quantity FROM cart_items WHERE user_id = ? AND dish_id = ?",
                                    (user["id"], dish_id)).fetchone()
            if not existing:
                raise TwiggyError("NOT_IN_CART", "That dish is not in your cart.", 404)
            if quantity == 0:
                conn.execute("DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], dish_id))
                continue
            if quantity > existing["quantity"]:
                dish = catalog.get_dish(conn, dish_id)
                current = conn.execute("SELECT restaurant_id FROM carts WHERE user_id = ?", (user["id"],)).fetchone()[0]
                if dish["restaurant_id"] != current:
                    raise TwiggyError("DIFFERENT_RESTAURANT", f"{dish['name']} is from another restaurant.", 409)
                if reasons := rules.violations(dish, restrictions):
                    raise TwiggyError("UNSAFE_DISH", f"{dish['name']}: {'; '.join(reasons)}.", 409, reasons=reasons)
            conn.execute("UPDATE cart_items SET quantity = ? WHERE user_id = ? AND dish_id = ?", (quantity, user["id"], dish_id))
        if not conn.execute("SELECT 1 FROM cart_items WHERE user_id = ? LIMIT 1", (user["id"],)).fetchone():
            conn.execute("UPDATE carts SET restaurant_id = NULL WHERE user_id = ?", (user["id"],))
        conn.execute("UPDATE carts SET version = version + 1 WHERE user_id = ?", (user["id"],))
        after = view_in(conn, user, restrictions)
        if max_total is not None and after["total"] > max_total and after["total"] > before["total"]:
            raise TwiggyError("OVER_BUDGET", f"Those changes would make the total ₹{after['total']}, above your limit of ₹{max_total}.",
                              409, total=after["total"], limit=max_total)
        return after


def clear_in(conn, user_id: str) -> None:
    conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user_id,))
    conn.execute("UPDATE carts SET restaurant_id = NULL, version = version + 1 WHERE user_id = ?", (user_id,))


def clear(user: dict) -> dict:
    with db.write() as conn:
        _ensure(conn, user["id"])
        clear_in(conn, user["id"])
        return view_in(conn, user)
