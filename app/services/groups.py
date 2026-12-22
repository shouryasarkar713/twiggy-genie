"""Group orders: a host shares a code, friends add dishes, the host moves them into their own cart
and orders through the normal preview/confirm flow. Every dish must be safe for the person who
adds it; at checkout it must also pass the host's cart rules for quantity and opening hours."""
from __future__ import annotations

import secrets
import time

from .. import db, rules
from ..errors import TwiggyError
from . import cart, catalog
from .users import restrictions_of


def _group(conn, code: str):
    row = conn.execute("SELECT * FROM group_orders WHERE code = ?", (code.upper(),)).fetchone()
    if not row:
        raise TwiggyError("GROUP_NOT_FOUND", "No group order with that code.", 404)
    return row


def _view(conn, row) -> dict:
    items = conn.execute(
        "SELECT g.dish_id, g.quantity, g.user_id, d.name, d.price, u.name member FROM group_items g "
        "JOIN dishes d ON d.id = g.dish_id JOIN users u ON u.id = g.user_id WHERE g.code = ? ORDER BY u.name, d.name", (row["code"],)).fetchall()
    restaurant = catalog.get_restaurant_row(conn, row["restaurant_id"])
    return {
        "code": row["code"], "status": row["status"], "restaurant_id": row["restaurant_id"], "restaurant_name": restaurant["name"],
        "items": [{"dish_id": i["dish_id"], "name": i["name"], "quantity": i["quantity"], "unit_price": i["price"], "member": i["member"]} for i in items],
        "subtotal": sum(i["price"] * i["quantity"] for i in items),
    }


def create(user: dict, restaurant_id: str) -> dict:
    with db.write() as conn:
        restaurant = catalog.get_restaurant_row(conn, restaurant_id)
        if not catalog.open_now(restaurant) or restaurant["city"] != user["city"]:
            raise TwiggyError("RESTAURANT_UNAVAILABLE", "That restaurant cannot take your order right now.", 409)
        code = secrets.token_hex(5).upper()
        conn.execute("INSERT INTO group_orders VALUES (?,?,?,'OPEN',?)", (code, user["id"], restaurant_id, time.time()))
        return _view(conn, _group(conn, code))


def get(code: str) -> dict:
    with db.read() as conn:
        return _view(conn, _group(conn, code))


def add_item(user: dict, code: str, dish_id: str, quantity: int) -> dict:
    cart._check_quantity(quantity)
    with db.write() as conn:
        group = _group(conn, code)
        if group["status"] != "OPEN":
            raise TwiggyError("GROUP_CLOSED", "This group order is closed.", 409)
        dish = catalog.get_dish(conn, dish_id)
        if dish["restaurant_id"] != group["restaurant_id"]:
            raise TwiggyError("WRONG_RESTAURANT", "That dish is not from this group's restaurant.", 409)
        reasons = rules.violations(dish, restrictions_of(user))
        if reasons:
            raise TwiggyError("UNSAFE_DISH", f"{dish['name']} {'; '.join(reasons)}.", 409, reasons=reasons)
        conn.execute("INSERT INTO group_items VALUES (?,?,?,?) ON CONFLICT (code, user_id, dish_id) DO UPDATE SET quantity = excluded.quantity",
                     (group["code"], user["id"], dish_id, quantity))
        return _view(conn, group)


def checkout(user: dict, code: str) -> dict:
    """Host only: copy the group's dishes into the host's cart. Unsafe-for-host dishes are refused,
    because the host's account places and pays for the order."""
    # Read and close in one transaction: a second checkout is refused and no late item is lost.
    with db.write() as conn:
        group = _group(conn, code)
        if group["host_id"] != user["id"]:
            raise TwiggyError("NOT_HOST", "Only the host can check out a group order.", 403)
        if group["status"] != "OPEN":
            raise TwiggyError("GROUP_CLOSED", "This group order is already closed.", 409)
        totals = conn.execute("SELECT dish_id, SUM(quantity) q FROM group_items WHERE code = ? GROUP BY dish_id", (group["code"],)).fetchall()
        if not totals:
            raise TwiggyError("EMPTY_GROUP", "Nobody has added anything yet.", 409)
        # Refuse before the group is closed or the host's cart is touched.
        restaurant = catalog.get_restaurant_row(conn, group["restaurant_id"])
        if not catalog.open_now(restaurant) or restaurant["city"] != user["city"]:
            raise TwiggyError("RESTAURANT_UNAVAILABLE", "That restaurant cannot take your order right now.", 409)
        if all(rules.violations(catalog.get_dish(conn, row["dish_id"]), restrictions_of(user)) for row in totals):
            raise TwiggyError("UNSAFE_DISH", "None of the group's dishes are allowed for you as host.", 409)
        conn.execute("UPDATE group_orders SET status = 'CLOSED' WHERE code = ?", (group["code"],))
    cart.clear(user)
    skipped, view = [], None
    for row in totals:
        try:
            view = cart.add(user, row["dish_id"], row["q"])
        except TwiggyError as error:
            skipped.append({"dish_id": row["dish_id"], "reason": error.message})
    return {"cart": view or cart.view(user), "skipped": skipped}
