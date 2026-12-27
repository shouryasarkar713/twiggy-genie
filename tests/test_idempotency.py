"""Safe retries: one key is one change, whatever happens to the reply. Every case checks the rows in the database, not
only the answer."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app import db
from app.config import settings
from app.errors import TwiggyError
from app.genie import agent
from app.genie import tools as mcp_tools
from app.services import cart, idempotency, orders
from helpers import call, dish
from test_stage0_final import _uid


def _key() -> str:
    return f"test-{uuid.uuid4().hex}"


def _q(sql, *args):
    with db.read() as conn:
        return [tuple(r) for r in conn.execute(sql, args)]


def _lines(client):
    return _q("SELECT dish_id, quantity FROM cart_items WHERE user_id = ? ORDER BY dish_id", _uid(client)["id"])


def _orders(client):
    return _q("SELECT id, status FROM orders WHERE user_id = ?", _uid(client)["id"])


def _records(client, status=None):
    return [r for r in _q("SELECT operation, key, status FROM idempotency_records WHERE actor_id = ?", _uid(client)["id"]) if status in (None, r[2])]


VEG = dict(veg_type="veg", price=lambda p: 100 <= p <= 250, allergens=[])


@pytest.fixture
def food(server):
    return dish(**VEG)["id"]


def _confirmation(client, food, quantity=1):
    assert call(client, "add_to_cart", dish_id=food, quantity=quantity)["ok"]
    preview = call(client, "preview_order", accept_over_budget=True)
    assert preview["ok"], preview
    return preview["preview"]["confirmation_id"]


# --- every operation, repeated -----------------------------------------------------------------------------------
def _prepare(name, client, food):
    if name == "place_order":
        return {"confirmation_id": _confirmation(client, food)}
    if name == "cancel_order":
        return {"order_id": call(client, "place_order", confirmation_id=_confirmation(client, food))["order"]["id"]}
    if name == "add_to_cart":
        return {"dish_id": food, "quantity": 2}
    version = call(client, "add_to_cart", dish_id=food, quantity=3)["cart"]["version"]
    return {
        "update_cart_item": {"dish_id": food, "quantity": 1},
        "clear_cart": {},
        "replace_cart_item": {"old_dish_id": food, "new_dish_id": _other(food)},
        "apply_cart_changes": {"operations": [{"action": "add", "dish_id": food, "quantity_to_add": 2}], "expected_version": version},
    }[name]


def _other(food):
    here = dish(id=food)["restaurant_id"]
    return dish(restaurant_id=here, id=lambda i: i != food, veg_type="veg", allergens=[])["id"]


WRITES = sorted(mcp_tools.WRITES)


@pytest.mark.parametrize("name", WRITES)
def test_sequential_and_concurrent_retries_return_the_first_result(make_user, food, name):
    client = make_user("veg", budget=5000)
    args, key = _prepare(name, client, food), _key()
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: call(client, name, idempotency_key=key, **args), range(4)))
    after = _lines(client), _orders(client)
    answers.append(call(client, name, idempotency_key=key, **args))
    assert all(a["ok"] for a in answers), answers
    assert sorted(a["replayed"] for a in answers) == [False, True, True, True, True]
    assert len({json.dumps({**a, "replayed": None}, sort_keys=True) for a in answers}) == 1
    assert (_lines(client), _orders(client)) == after
    assert (name, key, "succeeded") in _records(client)
    expected = {"add_to_cart": [(food, 2)], "update_cart_item": [(food, 1)], "clear_cart": [], "apply_cart_changes": [(food, 5)],
                "replace_cart_item": [(_other(food), 3)], "place_order": [], "cancel_order": []}[name]
    assert after[0] == expected and len(after[1]) == (name in ("place_order", "cancel_order"))


@pytest.mark.parametrize("name", WRITES)
def test_the_same_key_with_other_arguments_is_refused(make_user, food, name):
    client = make_user("veg", budget=5000)
    args, key = _prepare(name, client, food), _key()
    if name == "clear_cart":  # it has no arguments to change
        return
    assert call(client, name, idempotency_key=key, **args)["ok"]
    before = _lines(client), _orders(client)
    changed = {"add_to_cart": {"quantity": 3}, "update_cart_item": {"quantity": 2}, "apply_cart_changes": {"max_total": 4999},
               "replace_cart_item": {"new_dish_id": food}, "place_order": {"reconfirmation_id": "x"}, "cancel_order": {"reason": "x"}}[name]
    refused = call(client, name, idempotency_key=key, **{**args, **changed})
    assert refused["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert (_lines(client), _orders(client)) == before


def test_keys_belong_to_one_user_and_one_operation(make_user, food):
    one, two, key = make_user("veg", budget=5000), make_user("veg", budget=5000), _key()
    assert not call(one, "add_to_cart", dish_id=food, quantity=2, idempotency_key=key)["replayed"]
    other = call(two, "add_to_cart", dish_id=food, quantity=1, idempotency_key=key)
    assert other["ok"] and not other["replayed"] and _lines(two) == [(food, 1)]
    changed = call(one, "update_cart_item", dish_id=food, quantity=5, idempotency_key=key)
    assert changed["ok"] and not changed["replayed"] and _lines(one) == [(food, 5)]


def test_a_refusal_is_not_stored_so_the_same_key_may_try_again(make_user, food):
    client, key = make_user("veg", budget=5000), _key()
    args = {"dish_id": food, "quantity": 1, "idempotency_key": key}
    assert call(client, "update_cart_item", **args)["error"]["code"] == "NOT_IN_CART"
    assert _records(client) == []
    call(client, "add_to_cart", dish_id=food, quantity=3)
    assert call(client, "update_cart_item", **args)["ok"] and _lines(client) == [(food, 1)]


def test_a_dry_run_keeps_no_key(make_user, food):
    client, key = make_user("veg", budget=5000), _key()
    args = dict(operations=[{"action": "add", "dish_id": food, "quantity_to_add": 1}], expected_version=0, idempotency_key=key)
    assert call(client, "apply_cart_changes", dry_run=True, **args)["ok"]
    assert _records(client) == [] and _lines(client) == []
    assert not call(client, "apply_cart_changes", **args)["replayed"] and _lines(client) == [(food, 1)]


def test_a_large_order_asks_once_more_with_the_same_second_id(make_user, food):
    client = make_user("veg", budget=500)
    confirmation, first, second = _confirmation(client, food, 20), _key(), _key()
    asked = [call(client, "place_order", confirmation_id=confirmation, idempotency_key=first) for _ in range(2)]
    assert {a["error"]["code"] for a in asked} == {"RECONFIRMATION_REQUIRED"} and asked[0]["error"] == asked[1]["error"]
    assert _orders(client) == [] and _records(client, "continuation")
    again = asked[0]["error"]["details"]["reconfirmation_id"]
    placed = [call(client, "place_order", confirmation_id=confirmation, reconfirmation_id=again, idempotency_key=second) for _ in range(2)]
    assert placed[0]["ok"] and placed[1]["replayed"] and placed[0]["order"] == placed[1]["order"] and len(_orders(client)) == 1


def test_malformed_keys_and_the_production_rule(make_user, food, monkeypatch):
    client = make_user("veg", budget=5000)
    assert call(client, "add_to_cart", dish_id=food, idempotency_key="short")["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"
    monkeypatch.setenv("REQUIRE_IDEMPOTENCY_KEY", "1")
    assert call(client, "add_to_cart", dish_id=food)["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"
    refused = client.http.post("/api/cart/items", json={"dish_id": food, "quantity": 1})
    assert refused.status_code == 400 and _lines(client) == []
    assert call(client, "add_to_cart", dish_id=food, idempotency_key=_key())["ok"]


def test_production_requires_keys_unless_told_otherwise(monkeypatch):
    monkeypatch.delenv("REQUIRE_IDEMPOTENCY_KEY", raising=False)
    monkeypatch.setenv("TWIGGY_ENV", "production")
    assert settings.require_idempotency_key
    monkeypatch.setenv("REQUIRE_IDEMPOTENCY_KEY", "0")
    assert not settings.require_idempotency_key


# --- REST ---------------------------------------------------------------------------------------------------------
def test_rest_writes_replay_and_conflict(make_user, food):
    client, key = make_user("veg", budget=5000), _key()
    post = lambda path, body, k: client.http.post(path, json=body, headers={"Idempotency-Key": k})  # noqa: E731
    first, repeat = (post("/api/cart/items", {"dish_id": food, "quantity": 2}, key) for _ in range(2))
    assert first.json() == repeat.json() and repeat.headers["Idempotent-Replayed"] == "true" and _lines(client) == [(food, 2)]
    assert "Idempotent-Replayed" not in first.headers
    assert post("/api/cart/items", {"dish_id": food, "quantity": 3}, key).status_code == 409
    confirmation = call(client, "preview_order", accept_over_budget=True)["preview"]["confirmation_id"]
    key = _key()
    placed = [post("/api/orders", {"confirmation_id": confirmation}, key).json() for _ in range(2)]
    assert placed[0] == placed[1] and len(_orders(client)) == 1
    key = _key()
    order_id = placed[0]["id"]
    cancelled = [post(f"/api/orders/{order_id}/cancel", {"reason": ""}, key).json() for _ in range(2)]
    assert cancelled[0] == cancelled[1]


# --- failures around the commit -----------------------------------------------------------------------------------
class _Dies(BaseException):
    """The process stopping: no handler may tidy up."""


@pytest.mark.parametrize("when", ["before the change", "after the change, before the commit"])
def test_a_crash_before_the_commit_leaves_neither_change_nor_key(make_user, food, when):
    client, key = make_user("veg", budget=5000), _key()
    user = {"id": _uid(client)["id"]}

    def work():
        if when.startswith("after"):
            with db.write() as conn:
                conn.execute("INSERT INTO carts (user_id, version, restaurant_id) VALUES (?, 7, NULL) ON CONFLICT(user_id) DO UPDATE SET version = 7", (user["id"],))
        raise _Dies

    with pytest.raises(_Dies):
        idempotency.run(user["id"], "add_to_cart", key, {"dish_id": food, "quantity": 2}, work)
    assert _records(client) == [] and _q("SELECT 1 FROM carts WHERE user_id = ? AND version = 7", user["id"]) == []


def test_an_error_while_committing_leaves_neither(make_user, food, monkeypatch):
    client, key = make_user("veg", budget=5000), _key()
    from app.services import users
    user = users.get_user(_uid(client)["id"])
    real = db.connect

    class Failing:
        def __init__(self, conn):
            self._conn = conn

        def __getattr__(self, name):
            return getattr(self._conn, name)

        def execute(self, sql, *args):
            if sql.strip().upper() == "COMMIT":
                raise sqlite3.OperationalError("disk I/O error")
            return self._conn.execute(sql, *args)

        def commit(self):
            raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(db, "connect", lambda *a, **k: Failing(real(*a, **k)))
    with pytest.raises(sqlite3.OperationalError):
        idempotency.run(user["id"], "add_to_cart", key, {}, lambda: {"cart": cart.add(user, food, 2)})
    monkeypatch.undo()
    assert _records(client) == [] and _lines(client) == []


def test_settling_a_request_that_never_arrived_refuses_it_for_good(make_user, food):
    client, key = make_user("veg", budget=5000), _key()
    assert idempotency.settle(_uid(client)["id"], "add_to_cart", key) is None
    late = call(client, "add_to_cart", dish_id=food, quantity=2, idempotency_key=key)
    assert late["error"]["code"] == "IDEMPOTENCY_KEY_ABANDONED" and _lines(client) == []


def test_settling_a_request_that_was_applied_returns_its_result(make_user, food):
    client, key = make_user("veg", budget=5000), _key()
    first = call(client, "add_to_cart", dish_id=food, quantity=2, idempotency_key=key)
    assert idempotency.settle(_uid(client)["id"], "add_to_cart", key)["cart"]["total"] == first["cart"]["total"]
    assert _records(client) == [("add_to_cart", key, "succeeded")]


def test_retention_is_bounded_and_an_expired_key_is_a_new_request(make_user, food):
    client, keys = make_user("veg", budget=5000), [_key() for _ in range(3)]
    for key in keys:
        call(client, "add_to_cart", dish_id=food, quantity=1, idempotency_key=key)
    later = time.time() + settings.idempotency_retention_hours * 3600
    with db.write() as conn:
        conn.execute("UPDATE idempotency_records SET created_at = created_at - 1e6 WHERE actor_id = ?", (_uid(client)["id"],))
    assert idempotency.prune(batch=2) == 2 and len(_records(client)) == 1
    while idempotency.prune():
        pass
    assert _records(client) == [] and later
    assert not call(client, "add_to_cart", dish_id=food, quantity=1, idempotency_key=keys[0])["replayed"]
    assert _lines(client) == [(food, 4)]


# --- Genie's own writes ------------------------------------------------------------------------------------------
def _with_tools(client, work, state=None, conversation="conv-x"):
    state = state if state is not None else {**agent._new_state(), "default_budget": 5000}

    async def main():
        async def emit(_event):
            pass

        async with mcp_tools.connect(_uid(client)["id"], state, emit, "", conversation) as tools:
            return await work(tools)

    return asyncio.run(main())


@pytest.mark.parametrize("lost", ["before it arrives", "after the commit", "every reply"])
def test_genie_recovers_a_lost_reply(make_user, food, lost):
    client = make_user("veg", budget=5000)
    sent = []

    async def work(tools):
        real = tools._request

        async def flaky(name, args):
            if name != "add_to_cart":
                return await real(name, args)
            sent.append(args["idempotency_key"])
            if lost == "before it arrives" and len(sent) == 1:
                raise httpx.ConnectTimeout("no route")
            result = await real(name, args)
            if len(sent) == 1 or lost == "every reply":
                raise httpx.ReadTimeout("lost")
            return result

        tools._request = flaky
        return await tools.call("add_to_cart", dish_id=food, quantity=2)

    result = _with_tools(client, work)
    assert result["ok"], result
    assert len(set(sent)) == 1 and len(sent) == 2 and _lines(client) == [(food, 2)]


def test_genie_reports_a_write_that_never_arrived_as_not_done(make_user, food):
    client = make_user("veg", budget=5000)

    async def work(tools):
        async def dead(name, args):
            raise httpx.ConnectTimeout("no route")

        await tools._ensure_tool_schemas()
        tools._request = dead
        return await tools.call("add_to_cart", dish_id=food, quantity=2)

    assert _with_tools(client, work)["error"]["code"] == "NOT_APPLIED"
    assert _lines(client) == [] and [r[2] for r in _records(client)] == ["abandoned"]


def test_an_outcome_that_cannot_be_settled_is_unknown_and_settled_next_turn(make_user, food, monkeypatch):
    client, chat = make_user("veg", budget=5000), uuid.uuid4().hex
    state = {**agent._new_state(), "default_budget": 5000}

    async def work(tools):
        real = tools._request

        async def lost(name, args):
            await real(name, args)
            raise httpx.ReadTimeout("lost")

        await tools._ensure_tool_schemas()
        tools._request = lost
        with monkeypatch.context() as patch:
            patch.setattr(idempotency, "settle", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
            return await tools.call("add_to_cart", dish_id=food, quantity=2)

    result = _with_tools(client, work, state, chat)
    assert result["error"]["code"] == "UNKNOWN_OUTCOME" and "check your cart" in result["error"]["message"]
    agent.save_state(_uid(client)["id"], chat, state)
    turn = client.chat("show my cart", chat)
    notices = [e["message"] for e in turn["events"] if e["type"] == "notice"]
    assert notices == ["About your earlier message: the cart change was saved."] and _lines(client) == [(food, 2)]
    assert "uncertain" not in agent.load_state(_uid(client)["id"], chat)


def test_a_model_never_sees_or_sends_a_key(make_user, food):
    client = make_user("veg", budget=5000)

    async def work(tools):
        shown = await tools.definitions()
        return shown, await tools.call("cancel_order", order_id="ORD_X", idempotency_key="chosen-by-the-model")

    shown, refused = _with_tools(client, work)
    assert "idempotency_key" not in json.dumps([t["schema"] for t in shown])
    assert refused["error"]["code"] == "INVALID_ARGUMENTS"


def test_a_guest_of_a_group_order_can_retry_an_add(make_user, food):
    host = make_user("veg", budget=5000)
    restaurant = dish(id=food)["restaurant_id"]
    made = host.http.post("/api/group-orders", json={"restaurant_id": restaurant, "max_total": None, "per_person_limit": None})
    assert made.status_code in (200, 201), made.text
    group = made.json()["group"]["id"]
    key = {"Idempotency-Key": _key()}
    for _ in range(2):
        added = host.http.post(f"/api/group-orders/{group}/items", json={"dish_id": food, "quantity": 2}, headers=key)
        assert added.status_code == 201, added.text
    assert _q("SELECT SUM(quantity) FROM group_lines WHERE group_id = ?", group) == [(2,)]


def test_services_keep_their_own_rules_inside_a_unit(make_user, food):
    """A refusal inside the joined transaction undoes only its own block, and the outer one can go on."""
    client = make_user("veg", budget=5000)
    with db.unit() as conn:
        conn.execute("INSERT INTO carts (user_id, version, restaurant_id) VALUES (?, 3, NULL) ON CONFLICT(user_id) DO UPDATE SET version = 3", (_uid(client)["id"],))
        with pytest.raises(TwiggyError):
            orders.get({"id": _uid(client)["id"]}, "ORD_NONE")
        with pytest.raises(ValueError):
            with db.write() as inner:
                inner.execute("UPDATE carts SET version = 9 WHERE user_id = ?", (_uid(client)["id"],))
                raise ValueError
    assert _q("SELECT version FROM carts WHERE user_id = ?", _uid(client)["id"]) == [(3,)]
