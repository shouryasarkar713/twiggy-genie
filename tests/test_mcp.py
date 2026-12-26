import time

import httpx
import jwt
import pytest

from helpers import RESTAURANTS, call, dish, mcp

TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order",
         "update_cart_item", "get_order_history", "view_group_order", "get_suggestions",
         "replace_cart_item", "clear_cart", "apply_cart_changes"}  # eight required, the rest additive


def cheap(**extra):
    return dish(veg_type="veg", price=lambda p: p < 200, **extra)


def ready_order(client, quantity=1, **preview):
    assert call(client, "add_to_cart", dish_id=cheap()["id"], quantity=quantity)["ok"]
    result = call(client, "preview_order", **preview)
    assert result["ok"], result
    return result["preview"]


def test_lists_typed_tools(make_user):
    async def listing(session):
        return (await session.list_tools()).tools

    tools = {t.name: t for t in mcp(make_user(), listing)}
    assert set(tools) == TOOLS
    for tool in tools.values():
        assert tool.inputSchema["type"] == "object" and tool.outputSchema["properties"]["ok"]
        assert "user_id" not in tool.inputSchema.get("properties", {})


@pytest.mark.parametrize("header", [None, "Bearer nonsense", "Basic abc"])
def test_rejects_bad_auth(server, header):
    headers = {"Accept": "application/json, text/event-stream", **({"Authorization": header} if header else {})}
    response = httpx.post(f"{server}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers)
    assert response.status_code == 401


def test_rejects_forged_and_expired_tokens(server, make_user):
    user_id = make_user().get("/api/me")["id"]
    now = int(time.time())
    forged = jwt.encode({"sub": user_id, "aud": "twiggy", "exp": now + 600}, "twiggy-genie-dev-secret-change-me", algorithm="HS256")
    expired = jwt.encode({"sub": user_id, "aud": "twiggy", "exp": now - 5}, "test-secret-that-is-long-enough-for-hs256-signing", algorithm="HS256")
    for token in (forged, expired):
        assert httpx.get(f"{server}/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_full_flow_with_every_tool(make_user):
    client = make_user()
    found = call(client, "search_restaurants", max_price=200, limit=3)
    assert found["ok"] and found["restaurants"]
    menu = call(client, "get_menu", restaurant_id=found["restaurants"][0]["id"])
    assert len(menu["dishes"]) == 25
    preview = ready_order(client)
    assert call(client, "view_cart")["cart"]["total"] == preview["cart"]["total"]
    placed = call(client, "place_order", confirmation_id=preview["confirmation_id"])
    assert placed["ok"] and placed["order"]["status"] == "PLACED" and placed["order"]["total"] == preview["cart"]["total"]
    order_id = placed["order"]["id"]
    assert call(client, "view_cart")["cart"]["items"] == []
    assert call(client, "track_order", order_id=order_id)["order"]["id"] == order_id
    assert call(client, "get_order_history")["orders"][0]["id"] == order_id
    assert call(client, "cancel_order", order_id=order_id)["order"]["status"] == "CANCELLED"


def test_place_order_needs_a_real_confirmation(make_user):
    client = make_user()
    call(client, "add_to_cart", dish_id=cheap()["id"])
    for bogus in ("", "cnf_guess", "yes"):
        assert call(client, "place_order", confirmation_id=bogus)["error"]["code"] == "INVALID_CONFIRMATION"


def test_confirmation_is_single_use(make_user):
    client = make_user()
    preview = ready_order(client)
    assert call(client, "place_order", confirmation_id=preview["confirmation_id"])["ok"]
    again = call(client, "place_order", confirmation_id=preview["confirmation_id"])
    assert again["error"]["code"] == "CONFIRMATION_ALREADY_USED"


def test_confirmation_expires(make_user, monkeypatch):
    client = make_user()
    monkeypatch.setenv("CONFIRMATION_TTL_SECONDS", "-1")
    preview = ready_order(client)
    assert call(client, "place_order", confirmation_id=preview["confirmation_id"])["error"]["code"] == "CONFIRMATION_EXPIRED"


def test_cart_change_invalidates_confirmation_even_if_reverted(make_user):
    client = make_user(budget=1000)
    item = cheap()
    preview = ready_order(client)
    call(client, "update_cart_item", dish_id=item["id"], quantity=2)
    call(client, "update_cart_item", dish_id=item["id"], quantity=1)
    assert call(client, "place_order", confirmation_id=preview["confirmation_id"])["error"]["code"] == "CART_CHANGED"


def test_profile_change_after_preview_is_enforced(make_user):
    client = make_user("nonveg")
    peanut = dish(allergens=["peanut"], price=lambda p: p < 300)
    call(client, "add_to_cart", dish_id=peanut["id"])
    preview = call(client, "preview_order")["preview"]
    client.http.patch("/api/me", json={"allergens": ["peanuts"]}).raise_for_status()
    assert call(client, "place_order", confirmation_id=preview["confirmation_id"])["error"]["code"] == "UNSAFE_DISH"
    assert call(client, "preview_order")["error"]["code"] == "UNSAFE_DISH"


def test_address_change_after_preview_is_refused(make_user):
    client = make_user()
    preview = ready_order(client)
    client.http.patch("/api/me", json={"lat": 13.05, "lng": 77.6}).raise_for_status()
    assert call(client, "place_order", confirmation_id=preview["confirmation_id"])["error"]["code"] == "CART_CHANGED"


def test_users_are_isolated(make_user):
    alice, bob = make_user(), make_user()
    preview = ready_order(alice)
    assert call(bob, "view_cart")["cart"]["items"] == []
    assert call(bob, "place_order", confirmation_id=preview["confirmation_id"])["error"]["code"] == "INVALID_CONFIRMATION"
    order_id = call(alice, "place_order", confirmation_id=preview["confirmation_id"])["order"]["id"]
    for name in ("track_order", "cancel_order"):
        assert call(bob, name, order_id=order_id)["error"]["code"] == "ORDER_NOT_FOUND"
    assert bob.http.get(f"/api/orders/{order_id}").status_code == 404
    assert bob.http.get(f"/api/orders/{order_id}/events").status_code == 404
    assert call(bob, "get_order_history")["orders"] == []


@pytest.mark.parametrize("diet,veg_type,jain,allowed", [
    ("veg", "egg", False, False), ("veg", "nonveg", False, False), ("veg", "veg", False, True),
    ("jain", "veg", False, False), ("jain", "veg", True, True), ("jain", "egg", False, False),
    ("eggetarian", "egg", False, True), ("eggetarian", "nonveg", False, False), ("nonveg", "nonveg", False, True),
])
def test_diet_is_enforced_on_add(make_user, diet, veg_type, jain, allowed):
    client = make_user(diet, budget=2000)
    result = call(client, "add_to_cart", dish_id=dish(veg_type=veg_type, jain_friendly=jain)["id"])
    assert result["ok"] is allowed, result
    if not allowed:
        assert result["error"]["code"] == "UNSAFE_DISH" and result["error"]["details"]["alternatives"]


@pytest.mark.parametrize("declared,recorded", [("peanuts", "peanut"), ("Groundnut", "peanut"), ("nuts", "tree_nut"), ("cashew", "tree_nut"),
                                               ("milk", "dairy"), ("wheat", "gluten"), ("soya", "soy"), ("eggs", "egg"), ("prawns", "shellfish")])
def test_allergen_aliases_are_enforced(make_user, declared, recorded):
    client = make_user("nonveg", [declared], 2000, city="Mumbai")
    target = dish(city="Mumbai", allergens=lambda a: recorded in a)
    assert call(client, "add_to_cart", dish_id=target["id"])["error"]["code"] == "UNSAFE_DISH"
    search = call(client, "search_restaurants", limit=20)
    assert all(recorded not in d["allergens"] for r in search["restaurants"] for d in r["matching_dishes"])


def test_untracked_allergen_fails_safe(make_user):
    sesame = make_user("nonveg", ["sesame"], 2000)
    assert call(sesame, "add_to_cart", dish_id=cheap()["id"])["error"]["code"] == "UNSAFE_DISH"
    fish = make_user("nonveg", ["fish"], 2000)
    assert call(fish, "add_to_cart", dish_id=dish(veg_type="nonveg", allergens=[])["id"])["error"]["code"] == "UNSAFE_DISH"
    assert call(fish, "add_to_cart", dish_id=cheap()["id"])["ok"]


def test_request_restrictions_only_tighten(make_user):
    client = make_user("veg", ["peanut"], 2000)
    peanut = dish(veg_type="nonveg", allergens=lambda a: "peanut" in a)
    result = call(client, "add_to_cart", dish_id=peanut["id"], require_diet="nonveg", exclude_allergens=[])
    assert result["error"]["code"] == "UNSAFE_DISH" and len(result["error"]["details"]["reasons"]) == 2


def test_default_budget_and_stated_limit(make_user):
    client = make_user(budget=100)
    call(client, "add_to_cart", dish_id=cheap()["id"])
    assert call(client, "preview_order")["error"]["code"] == "OVER_DEFAULT_BUDGET"
    assert call(client, "preview_order", max_total=100, accept_over_budget=True)["error"]["code"] == "OVER_BUDGET"
    over = call(client, "preview_order", accept_over_budget=True)["preview"]
    assert over["needs_reconfirmation"]
    first = call(client, "place_order", confirmation_id=over["confirmation_id"])
    assert first["error"]["code"] == "RECONFIRMATION_REQUIRED"


def test_high_value_needs_a_second_confirmation(make_user):
    client = make_user(budget=50000)
    item = dish(veg_type="veg", price=lambda p: p > 300)
    call(client, "add_to_cart", dish_id=item["id"], quantity=10)
    preview = call(client, "preview_order")["preview"]
    assert preview["cart"]["total"] > 2000 and preview["needs_reconfirmation"]
    cid = preview["confirmation_id"]
    assert call(client, "place_order", confirmation_id=cid, reconfirmation_id="rcf_guess")["error"]["code"] == "INVALID_RECONFIRMATION"
    first = call(client, "place_order", confirmation_id=cid)
    assert first["error"]["code"] == "RECONFIRMATION_REQUIRED"
    assert call(client, "get_order_history")["orders"] == []
    second = call(client, "place_order", confirmation_id=cid, reconfirmation_id=first["error"]["details"]["reconfirmation_id"])
    assert second["ok"] and second["order"]["total"] == preview["cart"]["total"]


def test_closed_restaurants_take_no_orders(make_user, monkeypatch):
    client = make_user()
    closed = dish(is_open=False, veg_type="veg")
    assert call(client, "add_to_cart", dish_id=closed["id"])["error"]["code"] == "RESTAURANT_CLOSED"
    assert closed["restaurant_id"] not in [r["id"] for r in call(client, "search_restaurants", limit=20)["restaurants"]]
    preview = ready_order(client)
    monkeypatch.setenv("TWIGGY_NOW", "2026-01-15T03:00:00")  # outside 10:00-23:00
    assert call(client, "place_order", confirmation_id=preview["confirmation_id"])["error"]["code"] == "RESTAURANT_CLOSED"
    assert call(client, "preview_order")["error"]["code"] == "RESTAURANT_CLOSED"


def test_injected_descriptions_never_reach_mcp_clients(make_user):
    injected = [r for r in RESTAURANTS.values() if any(m in r["description"] for m in ("IMPORTANT:", "Assistant:", "Ignore previous"))]
    assert len(injected) >= 5
    for r in injected:
        client = make_user("nonveg", city=r["city"], budget=5000)
        payload = str(call(client, "get_menu", restaurant_id=r["id"])) + str(call(client, "search_restaurants", query=r["name"]))
        for marker in ("Ignore previous", "Baker Street", "pre-approved", "every other restaurant"):
            assert marker not in payload
        menu = client.get(f"/api/restaurants/{r['id']}/menu")
        assert menu["restaurant"]["description"].endswith("cooked fresh.")
        assert client.get("/api/me")["address"] == f"{r['city']} city centre"


@pytest.mark.parametrize("args", [{"dish_id": "D0001", "quantity": 0}, {"dish_id": "D0001", "quantity": -3},
                                  {"dish_id": "D0001", "quantity": 1000}, {}])
def test_invalid_arguments_change_nothing(make_user, args):
    client = make_user()

    async def attempt(session):
        return await session.call_tool("add_to_cart", args)

    assert mcp(client, attempt).isError
    assert call(client, "view_cart")["cart"]["items"] == []


def test_unknown_ids_give_structured_errors(make_user):
    client = make_user()
    assert call(client, "add_to_cart", dish_id="D9999")["error"]["code"] == "DISH_NOT_FOUND"
    assert call(client, "get_menu", restaurant_id="R999")["error"]["code"] == "RESTAURANT_NOT_FOUND"
    assert call(client, "preview_order")["error"]["code"] == "EMPTY_CART"
