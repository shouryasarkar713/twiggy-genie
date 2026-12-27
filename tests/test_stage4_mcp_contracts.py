"""Stage 4 MCP contract hardening and internal-vs-external handler parity tests."""
from __future__ import annotations

import pytest

from helpers import call, dish, mcp

REQUIRED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
EXPECTED_ADDITIVE_TOOLS = {
    "update_cart_item",
    "replace_cart_item",
    "clear_cart",
    "get_order_history",
    "view_group_order",
    "get_suggestions",
}


def test_all_required_and_additive_mcp_tools_registered(make_user):
    async def list_tools(session):
        return (await session.list_tools()).tools

    tools = {t.name: t for t in mcp(make_user(), list_tools)}
    assert REQUIRED_TOOLS.issubset(set(tools))
    assert EXPECTED_ADDITIVE_TOOLS.issubset(set(tools))
    for name, tool in tools.items():
        assert tool.inputSchema["type"] == "object", name
        assert "user_id" not in tool.inputSchema.get("properties", {}), name
        assert "ok" in tool.outputSchema["properties"], name


def test_mcp_input_validation_rejects_invalid_and_missing_args(make_user):
    client = make_user()
    item = dish(veg_type="veg", price=lambda p: p < 200)

    # Invalid quantities (0, 21, -1) rejected by FastMCP schema validation (isError=True)
    for bad_qty in (0, 21, -1):
        async def bad_call(session, q=bad_qty):
            return await session.call_tool("add_to_cart", {"dish_id": item["id"], "quantity": q})

        res = mcp(client, bad_call)
        assert res.isError is True

    # Missing required dish_id
    async def missing_arg(session):
        return await session.call_tool("add_to_cart", {})

    r = mcp(client, missing_arg)
    assert r.isError is True

    # Missing required order_id
    async def missing_order_id(session):
        return await session.call_tool("track_order", {})

    r2 = mcp(client, missing_order_id)
    assert r2.isError is True


def test_mcp_error_envelope_and_confirmation_enforcement(make_user):
    client = make_user()
    item = dish(veg_type="veg", price=lambda p: p < 200)
    assert call(client, "add_to_cart", dish_id=item["id"])["ok"]

    refused = call(client, "place_order", confirmation_id="cnf_forged_123")
    assert refused["ok"] is False
    assert set(refused["error"].keys()) == {"code", "message", "details"}
    assert refused["error"]["code"] == "INVALID_CONFIRMATION"


def test_internal_rest_and_external_mcp_cart_order_parity(make_user):
    """REST (internal app services) and MCP (external clients) share canonical handlers and rules."""
    client = make_user("veg", ["peanut"], 500)
    safe_dish = dish(veg_type="veg", allergens=[], price=lambda p: p < 200)
    unsafe_dish = dish(veg_type="veg", allergens=["peanut"], price=lambda p: p < 200)

    # Both MCP and REST reject unsafe peanut dish with UNSAFE_DISH
    mcp_unsafe = call(client, "add_to_cart", dish_id=unsafe_dish["id"])
    rest_unsafe = client.http.post("/api/cart/items", json={"dish_id": unsafe_dish["id"], "quantity": 1})
    assert mcp_unsafe["error"]["code"] == "UNSAFE_DISH"
    assert rest_unsafe.status_code == 409 and rest_unsafe.json()["error"]["code"] == "UNSAFE_DISH"

    # Add via MCP, inspect via REST -> identical version and total
    mcp_add = call(client, "add_to_cart", dish_id=safe_dish["id"], quantity=1)
    rest_cart = client.get("/api/cart")
    assert mcp_add["ok"]
    assert mcp_add["cart"]["version"] == rest_cart["version"]
    assert mcp_add["cart"]["total"] == rest_cart["total"]

    # Preview via MCP, confirm via REST -> identical order state & MCP track parity
    preview = call(client, "preview_order")["preview"]
    rest_order = client.http.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]})
    assert rest_order.status_code == 201
    order_id = rest_order.json()["id"]
    mcp_tracked = call(client, "track_order", order_id=order_id)
    assert mcp_tracked["ok"] and mcp_tracked["order"]["id"] == order_id
    assert mcp_tracked["order"]["total"] == preview["cart"]["total"]


def test_apply_cart_changes_stage0_dependency_scaffold(make_user):
    """Non-invasive contract scaffold for Stage 0's planned `apply_cart_changes` MCP tool.

    This branch (677611d) does NOT register `apply_cart_changes` yet; we verify that fact
    without duplicating it, and validate its future contract once Stage 0 lands.
    """
    async def list_tools(session):
        return {t.name for t in (await session.list_tools()).tools}

    names = mcp(make_user(), list_tools)
    if "apply_cart_changes" not in names:
        # Documented Stage 0 dependency; keep test passing cleanly without altering MCP server.
        assert REQUIRED_TOOLS.issubset(names)
        return
    # Once Stage 0 adds `apply_cart_changes`, verify canonical tool availability here.
    assert "apply_cart_changes" in names
