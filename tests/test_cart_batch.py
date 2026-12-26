"""apply_cart_changes: the one contract for compound cart changes, for external MCP clients and for Genie."""
from __future__ import annotations

import uuid

import pytest

from app.genie import tools as genie_tools
from app.services import cart as cart_svc, users
from helpers import DISHES, RESTAURANTS, call, mcp
from test_llm_planner import model  # noqa: F401
from test_stage0_final import CHILLI, NOODLES, PREVIEW, RICE, _add, _snapshot, _uid

HOME = next(d for d in DISHES if d["id"] == NOODLES)["restaurant_id"]
ELSEWHERE = next(d["id"] for d in DISHES if d["restaurant_id"] != HOME and d["veg_type"] == "veg"
                 and RESTAURANTS[d["restaurant_id"]]["is_open"] and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
                 and RESTAURANTS[d["restaurant_id"]]["open_hours"] == "10:00-23:00")


def add(dish_id, n=1, **extra):
    return {"action": "add", "dish_id": dish_id, "quantity_to_add": n, **extra}


def total(dish_id, n, **extra):
    return {"action": "set_total", "dish_id": dish_id, "total_quantity": n, **extra}


def remove(dish_id):
    return {"action": "remove", "dish_id": dish_id}


def swap(old, new):
    return {"action": "replace", "dish_id": old, "new_dish_id": new}


def batch(client, *operations, version=None, **extra):
    if version is None:
        version = client.get("/api/cart")["version"]
    return call(client, "apply_cart_changes", operations=list(operations), expected_version=version, **extra)


def lines(client):
    return [(i["dish_id"], i["quantity"]) for i in client.get("/api/cart")["items"]]


@pytest.fixture
def client(make_user):
    return make_user("veg", [], 5000)


def test_the_tool_has_a_typed_contract_and_the_eight_required_tools_are_still_there(client):
    async def listing(session):
        return (await session.list_tools()).tools

    tools = {t.name: t for t in mcp(client, listing)}
    assert {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order",
            "cancel_order"} <= set(tools)
    schema = tools["apply_cart_changes"].inputSchema
    assert set(schema["required"]) == {"operations", "expected_version"}
    operation = schema["$defs"]["CartOperation"]
    assert operation["properties"]["action"]["enum"] == ["add", "set_total", "remove", "replace"]
    assert {"quantity_to_add", "total_quantity"} <= set(operation["properties"]) and "quantity" not in operation["properties"]
    assert operation["additionalProperties"] is False
    assert tools["apply_cart_changes"].outputSchema["properties"]["applied"]


def test_add_increases_and_set_total_sets(client):
    assert batch(client, add(NOODLES, 2))["ok"]
    assert batch(client, add(NOODLES, 2))["ok"] and lines(client) == [(NOODLES, 4)]
    assert batch(client, total(NOODLES, 2))["ok"] and lines(client) == [(NOODLES, 2)]


def test_a_mixed_batch_is_one_version(client):
    batch(client, add(NOODLES, 2), add(CHILLI, 1))
    result = batch(client, total(NOODLES, 3), remove(CHILLI), add(RICE, 1))
    assert result["ok"] and result["applied"] and result["cart"]["version"] == 2
    assert lines(client) == [(NOODLES, 3), (RICE, 1)]
    assert batch(client, swap(NOODLES, CHILLI))["cart"]["version"] == 3 and lines(client) == [(CHILLI, 3), (RICE, 1)]


BAD = {
    "unknown-dish": ([total(NOODLES, 3), add("D999999")], "DISH_NOT_FOUND", 1),
    "line-not-held": ([total(NOODLES, 3), total(RICE, 2)], "NOT_IN_CART", 1),
    "remove-not-held": ([remove(NOODLES), remove(RICE)], "NOT_IN_CART", 1),
    "another-restaurant": ([total(NOODLES, 3), add(ELSEWHERE)], "DIFFERENT_RESTAURANT", 1),
    "two-restaurants-replacing": ([add(NOODLES, replace_other_restaurant=True), add(ELSEWHERE, replace_other_restaurant=True)],
                                  "DIFFERENT_RESTAURANT", None),
    "replace-cart-and-edit-it": ([total(NOODLES, 3), add(ELSEWHERE, replace_other_restaurant=True)], "CONFLICTING_CHANGES", None),
    "same-dish-twice": ([total(NOODLES, 3), remove(NOODLES)], "CONFLICTING_CHANGES", 1),
    "swap-onto-a-named-dish": ([add(RICE), swap(NOODLES, RICE)], "CONFLICTING_CHANGES", 1),
    "too-many-plates": ([add(RICE), total(NOODLES, 21)], "INVALID_QUANTITY", None),
    "sum-too-many": ([add(RICE), add(NOODLES, 20)], "INVALID_QUANTITY", 1),
    "wrong-field": ([add(RICE), {"action": "add", "dish_id": NOODLES, "total_quantity": 2}], "INVALID_OPERATION", 1),
    "no-quantity": ([add(RICE), {"action": "set_total", "dish_id": NOODLES}], "INVALID_OPERATION", 1),
    "nothing": ([], "INVALID_OPERATION", None),
}


@pytest.mark.parametrize("case", sorted(BAD))
def test_one_bad_operation_changes_nothing(client, case):
    operations, code, at = BAD[case]
    batch(client, add(NOODLES, 2))
    before = _snapshot(client)
    result = batch(client, *operations)
    assert not result["ok"] and result["error"]["code"] == code, result
    assert at is None or result["error"]["details"]["operation"] == at
    assert _snapshot(client) == before


def test_an_unknown_field_such_as_quantity_is_refused(client):
    async def attempt(session):
        return await session.call_tool("apply_cart_changes", {"expected_version": 0, "operations": [
            {"action": "add", "dish_id": NOODLES, "quantity": 2}]})

    assert mcp(client, attempt).isError and lines(client) == []


def test_the_accounts_restrictions_cannot_be_weakened_by_an_operation(make_user):
    client = make_user("veg", ["dairy"], 5000)
    result = batch(client, add(NOODLES), add(CHILLI, require_diet="nonveg", exclude_allergens=[]), require_diet="nonveg",
                   exclude_allergens=[])
    assert result["error"]["code"] == "UNSAFE_DISH" and result["error"]["details"]["operation"] == 1
    assert lines(client) == []


def test_extra_restrictions_tighten_one_operation_or_the_whole_batch(client):
    assert batch(client, add(CHILLI, exclude_allergens=["dairy"]))["error"]["code"] == "UNSAFE_DISH"
    assert batch(client, add(NOODLES), add(CHILLI), exclude_allergens=["dairy"])["error"]["code"] == "UNSAFE_DISH"
    assert lines(client) == []


def test_the_spending_limit_is_checked_on_the_result(client):
    batch(client, add(NOODLES))
    held = client.get("/api/cart")["total"]
    result = batch(client, add(RICE), total(NOODLES, 2), max_total=held + 10)
    assert result["error"]["code"] == "OVER_BUDGET" and lines(client) == [(NOODLES, 1)]


def test_a_dry_run_reports_the_result_and_writes_nothing(client):
    batch(client, add(NOODLES))
    result = batch(client, add(RICE), dry_run=True)
    assert result["ok"] and not result["applied"] and result["cart"]["version"] == 1
    assert [i["dish_id"] for i in result["cart"]["items"]] == [NOODLES, RICE] and lines(client) == [(NOODLES, 1)]


def test_a_resent_batch_cannot_apply_twice(client):
    first = batch(client, add(NOODLES, 2), version=0)
    again = batch(client, add(NOODLES, 2), version=0)
    assert first["ok"] and again["error"]["code"] == "CART_CHANGED" and lines(client) == [(NOODLES, 2)]


def test_a_stale_version_is_refused(client):
    batch(client, add(NOODLES))
    call(client, "add_to_cart", dish_id=RICE)
    result = batch(client, total(NOODLES, 3), version=1)
    assert result["error"]["code"] == "CART_CHANGED" and lines(client) == [(NOODLES, 1), (RICE, 1)]


def test_a_batch_touches_only_the_callers_cart(make_user):
    alice, bob = make_user(), make_user()
    batch(alice, add(NOODLES))
    assert batch(bob, total(NOODLES, 2), version=0)["error"]["code"] == "NOT_IN_CART"
    assert lines(alice) == [(NOODLES, 1)] and lines(bob) == []


def test_genie_writes_through_the_same_handler(make_user, model, monkeypatch):
    client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    seen, real = [], cart_svc.apply_batch

    def recording(user, operations, **kwargs):
        seen.append((user["id"], [o["action"] for o in operations], kwargs["dry_run"], kwargs["expected_version"]))
        return real(user, operations, **kwargs)

    monkeypatch.setattr(cart_svc, "apply_batch", recording)
    model.script = [[_add(NOODLES)], [_add(RICE)], [PREVIEW], "Done."]
    client.chat("add one veg hakka noodles and one schezwan fried rice", chat)
    me = _uid(client)["id"]
    assert seen == [(me, ["add"], True, 0), (me, ["add", "add"], True, 0), (me, ["add", "add"], False, 0)]
    assert not hasattr(genie_tools, "cart_service")


def test_the_model_is_not_offered_the_batch_tool_and_cannot_call_it(make_user, model):
    client = make_user("veg", [], 5000)
    model.script = [[("apply_cart_changes", {"operations": [add(NOODLES)], "expected_version": 0})], "Done."]
    turn = client.chat("add one veg hakka noodles", uuid.uuid4().hex)
    offered = {t["function"]["name"] for t in model.requests[0]["tools"]}
    assert "apply_cart_changes" not in offered and lines(client) == []
    assert [e["code"] for e in turn["done"]["ledger"] if e["name"] == "apply_cart_changes"] == ["UNKNOWN_TOOL"]
