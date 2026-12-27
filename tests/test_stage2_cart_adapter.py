"""Canonical Stage 0 `apply_cart_changes` contract adapter tests (P1-11).

Contract reference: committed Stage 0 commit `a1d62a3`.
NOTE: Later Stage 0 changes after `a1d62a3` are pending revalidation after Stage 0 settles.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.genie import cart_adapter, fsm
from app.genie.intent_frame import CartOperation


class _Stage0A1d62a3CartOp(BaseModel):
    """Exact mirror of `a1d62a3:app/schemas.py::CartOperation` for contract verification."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["add", "set_total", "remove", "replace"]
    dish_id: str
    quantity_to_add: int | None = None
    total_quantity: int | None = None
    new_dish_id: str | None = None
    replace_other_restaurant: bool = False
    require_diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    exclude_allergens: list[str] | None = None


MENU = [
    {"id": "D1", "name": "Masala Dosa"},
    {"id": "D2", "name": "Garlic Naan"},
    {"id": "D3", "name": "Butter Naan"},
    {"id": "D4", "name": "Idli Sambar"},
    {"id": "D5", "name": "Paneer Tikka"},
]

CART = {
    "version": 7,
    "items": [
        {"dish_id": "D1", "name": "Masala Dosa", "quantity": 1},
        {"dish_id": "D4", "name": "Idli Sambar", "quantity": 2},
    ],
}


def test_p1_11_fsm_emits_canonical_apply_cart_changes():
    res = fsm.transition(
        fsm.ConversationState(),
        fsm.make_event("e1", "CART_EDIT_REQUESTED", operations=(), expected_version=7),
        fsm.TransitionContext(now=1.0, cart_version=7),
    )
    assert res.accepted
    tools = [e.tool_name for e in res.effects if e.kind == "CALL_TOOL"]
    assert tools == ["apply_cart_changes"]
    assert res.state.pending_effect is not None and res.state.pending_effect.effect_type == "apply_cart_changes"


def test_p1_11_translates_add_set_remove_replace_to_a1d62a3_contract():
    ops = [
        CartOperation(action="add", item_name="Garlic Naan", quantity=2),
        CartOperation(action="set", item_name="Masala Dosa", quantity=3),
        CartOperation(action="remove", dish_id="D4"),
        CartOperation(action="replace", item_name="Masala Dosa", replacement_item_name="Paneer Tikka"),
    ]
    # Remove duplicate D1 by testing replace on its own too
    res = cart_adapter.translate_cart_operations(
        ops[:3], cart_view=CART, menu_dishes=MENU, expected_version=7, max_total=500, dry_run=True
    )
    assert res.ok
    assert res.tool_name == "apply_cart_changes"
    assert res.arguments["expected_version"] == 7
    assert res.arguments["dry_run"] is True
    assert res.arguments["max_total"] == 500
    validated = [_Stage0A1d62a3CartOp.model_validate(o) for o in res.arguments["operations"]]
    assert [(v.action, v.dish_id, v.quantity_to_add, v.total_quantity) for v in validated] == [
        ("add", "D2", 2, None),
        ("set_total", "D1", None, 3),
        ("remove", "D4", None, None),
    ]

    rep = cart_adapter.translate_cart_operations(
        [ops[3]], cart_view=CART, menu_dishes=MENU, expected_version=7
    )
    assert rep.ok
    v_rep = _Stage0A1d62a3CartOp.model_validate(rep.arguments["operations"][0])
    assert v_rep.action == "replace" and v_rep.dish_id == "D1" and v_rep.new_dish_id == "D5"


def test_p1_11_set_zero_maps_to_remove():
    res = cart_adapter.translate_cart_operations(
        [CartOperation(action="set", dish_id="D1", quantity=0)],
        cart_view=CART,
        menu_dishes=MENU,
    )
    assert res.ok
    assert res.arguments["operations"] == [{"action": "remove", "dish_id": "D1"}]


def test_p1_11_rejects_ambiguous_names_unknown_dish_ids_and_stale_versions():
    amb = cart_adapter.translate_cart_operations(
        [CartOperation(action="add", item_name="naan", quantity=1)], cart_view=CART, menu_dishes=MENU
    )
    assert not amb.ok and amb.error_code == "AMBIGUOUS_ITEM" and amb.needs_clarification is True

    bad_id = cart_adapter.translate_cart_operations(
        [CartOperation(action="add", dish_id="D999", quantity=1)], cart_view=CART, menu_dishes=MENU
    )
    assert not bad_id.ok and bad_id.error_code == "UNKNOWN_DISH_ID"

    stale = cart_adapter.translate_cart_operations(
        [CartOperation(action="add", dish_id="D2", quantity=1)],
        cart_view=CART,
        menu_dishes=MENU,
        expected_version=6,
    )
    assert not stale.ok and stale.error_code == "CART_CHANGED"

    dup = cart_adapter.translate_cart_operations(
        [
            CartOperation(action="add", dish_id="D1", quantity=1),
            CartOperation(action="set", dish_id="D1", quantity=3),
        ],
        cart_view=CART,
        menu_dishes=MENU,
    )
    assert not dup.ok and dup.error_code == "DUPLICATE_DISH_IN_BATCH"


def test_p1_11_clear_atomic_batch_and_size_limit():
    ok = cart_adapter.translate_cart_operations(
        [CartOperation(action="clear")], cart_view=CART, menu_dishes=MENU
    )
    assert ok.ok
    assert ok.arguments["operations"] == [
        {"action": "remove", "dish_id": "D1"},
        {"action": "remove", "dish_id": "D4"},
    ]

    oversized = {
        "version": 1,
        "items": [{"dish_id": f"D{i}", "name": f"Dish {i}", "quantity": 1} for i in range(21)],
    }
    too_big = cart_adapter.translate_cart_operations([CartOperation(action="clear")], cart_view=oversized)
    assert not too_big.ok and too_big.error_code == "UNSUPPORTED_BATCH_SIZE"


def test_p1_11_partial_remove_relative_delta_mismatch_substring_and_noop():
    menu_with_momos = [
        {"id": "D1", "name": "Butter Naan"},
        {"id": "D2", "name": "Rasmalai"},
        {"id": "D3", "name": "Steamed Momos"},
        {"id": "D4", "name": "Garlic Naan"},
    ]
    cart_4 = {"version": 3, "items": [{"dish_id": "D1", "name": "Butter Naan", "quantity": 4}]}

    # Remove 1 of 4 naan -> set_total(3), NOT full line removal
    rem1 = cart_adapter.translate_cart_operations(
        [CartOperation(action="remove", item_name="Butter Naan", quantity=1)],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert rem1.ok and rem1.arguments["operations"] == [{"action": "set_total", "dish_id": "D1", "total_quantity": 3}]

    # Remove with negative relative_delta=-1 -> set_total(3)
    rem_delta = cart_adapter.translate_cart_operations(
        [CartOperation(action="remove", item_name="Butter Naan", relative_delta=-1)],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert rem_delta.ok and rem_delta.arguments["operations"] == [{"action": "set_total", "dish_id": "D1", "total_quantity": 3}]

    # Remove 4 of 4 naan -> full remove
    rem_all = cart_adapter.translate_cart_operations(
        [CartOperation(action="remove", item_name="Butter Naan", quantity=4)],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert rem_all.ok and rem_all.arguments["operations"] == [{"action": "remove", "dish_id": "D1"}]

    # Remove 5 of 4 naan -> rejected for clarification
    rem_too_many = cart_adapter.translate_cart_operations(
        [CartOperation(action="remove", item_name="Butter Naan", quantity=5)],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert not rem_too_many.ok and rem_too_many.error_code == "INVALID_QUANTITY" and rem_too_many.needs_clarification

    # set with only relative_delta=-1 is valid in IntentFrame and translates to set_total(3)
    set_delta_op = CartOperation(action="set", dish_id="D1", relative_delta=-1)
    set_delta = cart_adapter.translate_cart_operations([set_delta_op], cart_view=cart_4, menu_dishes=menu_with_momos)
    assert set_delta.ok and set_delta.arguments["operations"] == [{"action": "set_total", "dish_id": "D1", "total_quantity": 3}]

    # Contradicting dish_id and item_name rejected (no silent override to Rasmalai)
    mismatch = cart_adapter.translate_cart_operations(
        [CartOperation(action="add", dish_id="D2", item_name="Butter Naan", quantity=1)],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert not mismatch.ok and mismatch.error_code == "DISH_ID_NAME_MISMATCH" and mismatch.needs_clarification

    # Unsafe substring matching rejected ("tea" must not match "Steamed Momos")
    substr = cart_adapter.translate_cart_operations(
        [CartOperation(action="add", item_name="tea", quantity=1)],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert not substr.ok and substr.error_code == "ITEM_NOT_FOUND"

    # set on item not in cart rejected cleanly
    not_in_cart = cart_adapter.translate_cart_operations(
        [CartOperation(action="set", dish_id="D2", quantity=2)],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert not not_in_cart.ok and not_in_cart.error_code == "ITEM_NOT_IN_CART"

    # Same-dish replace rejected (no unnecessary version bump)
    noop = cart_adapter.translate_cart_operations(
        [CartOperation(action="replace", dish_id="D1", replacement_dish_id="D1")],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert not noop.ok and noop.error_code == "NO_OP_REPLACE"

    # Duplicate replacement target dish_id caught before sending batch
    dup_rep = cart_adapter.translate_cart_operations(
        [
            CartOperation(action="replace", dish_id="D1", replacement_dish_id="D4"),
            CartOperation(action="add", dish_id="D4", quantity=1),
        ],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert not dup_rep.ok and dup_rep.error_code == "DUPLICATE_DISH_IN_BATCH"

    # Empty cart clear rejected
    empty_clear = cart_adapter.translate_cart_operations(
        [CartOperation(action="clear")],
        cart_view={"version": 0, "items": []},
        menu_dishes=menu_with_momos,
    )
    assert not empty_clear.ok and empty_clear.error_code == "EMPTY_CART"

    # Boolean quantity in cart_view must not be treated as integer 1
    bool_cart = {"version": 1, "items": [{"dish_id": "D1", "name": "Butter Naan", "quantity": True}]}
    bool_rem = cart_adapter.translate_cart_operations(
        [CartOperation(action="remove", item_name="Butter Naan", quantity=1)],
        cart_view=bool_cart,
    )
    assert not bool_rem.ok and bool_rem.error_code == "ITEM_NOT_IN_CART"

    # Invalid max_total rejected before sending to MCP
    for bad_max in (False, True, 0, -10, "500"):
        bad_mt = cart_adapter.translate_cart_operations(
            [CartOperation(action="add", dish_id="D1", item_name="Butter Naan", quantity=1)],
            cart_view=cart_4,
            menu_dishes=menu_with_momos,
            max_total=bad_max,  # type: ignore[arg-type]
        )
        assert not bad_mt.ok and bad_mt.error_code == "INVALID_MAX_TOTAL"

    # menu_dishes input list must not be mutated with cart-only items
    menu_copy = [{"id": "D1", "name": "Butter Naan"}]
    cart_adapter.translate_cart_operations(
        [CartOperation(action="add", dish_id="D1", quantity=1)],
        cart_view={"version": 1, "items": [{"dish_id": "D99", "name": "Extra", "quantity": 1}]},
        menu_dishes=menu_copy,
    )
    assert menu_copy == [{"id": "D1", "name": "Butter Naan"}]

    # Conflicting quantity and relative_delta rejected on add, set, and remove
    add_conflict = cart_adapter.translate_cart_operations(
        [CartOperation(action="add", dish_id="D1", item_name="Butter Naan", quantity=1, relative_delta=3)],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert not add_conflict.ok and add_conflict.error_code == "INVALID_QUANTITY"

    set_conflict = cart_adapter.translate_cart_operations(
        [CartOperation(action="set", dish_id="D1", quantity=2, relative_delta=-1)],  # 4 + (-1) != 2
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert not set_conflict.ok and set_conflict.error_code == "INVALID_QUANTITY"

    rem_conflict = cart_adapter.translate_cart_operations(
        [CartOperation(action="remove", dish_id="D1", quantity=1, relative_delta=-2)],
        cart_view=cart_4,
        menu_dishes=menu_with_momos,
    )
    assert not rem_conflict.ok and rem_conflict.error_code == "INVALID_QUANTITY"


def test_p1_11_adapter_against_real_registered_stage0_apply_cart_changes_handler(server):
    import asyncio
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from app.config import settings
    from app.services import users
    from app.services.users import issue_token

    user = users.create_user(
        email=None,
        password=None,
        name="Adapter Contract",
        diet="nonveg",
        allergens=[],
        budget=5000,
        city="Hyderabad",
    )

    async def work():
        headers = {"Authorization": f"Bearer {issue_token(user['id'])}"}
        async with httpx.AsyncClient(headers=headers, timeout=30, limits=httpx.Limits(max_keepalive_connections=0)) as http:
            async with streamable_http_client(settings.internal_mcp_url, http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    found = (await session.call_tool("search_restaurants", {"query": ""})).structuredContent
                    # Pick a restaurant with at least 2 safe dishes that have distinct names
                    unique_dishes: list[dict] = []
                    for r in found["restaurants"]:
                        menu_resp = (await session.call_tool("get_menu", {"restaurant_id": r["id"], "only_safe": True})).structuredContent
                        cand = [d for d in menu_resp["dishes"] if d["safe_for_you"]]
                        name_counts: dict[str, int] = {}
                        for d in cand:
                            k = d["name"].strip().lower()
                            name_counts[k] = name_counts.get(k, 0) + 1
                        uniq = [d for d in cand if name_counts[d["name"].strip().lower()] == 1]
                        if len(uniq) >= 2:
                            dishes = cand
                            unique_dishes = uniq
                            break
                    assert len(unique_dishes) >= 2
                    d1, d2 = unique_dishes[0], unique_dishes[1]

                    # Empty cart
                    c0 = (await session.call_tool("view_cart", {})).structuredContent["cart"]
                    assert c0["items"] == []

                    # 1. Dry-run add via real registered apply_cart_changes
                    tx_dry = cart_adapter.translate_cart_operations(
                        [CartOperation(action="add", dish_id=d1["id"], item_name=d1["name"], quantity=4)],
                        cart_view=c0,
                        menu_dishes=dishes,
                        dry_run=True,
                    )
                    assert tx_dry.ok
                    r_dry = (await session.call_tool(tx_dry.tool_name, tx_dry.arguments)).structuredContent
                    assert r_dry["ok"] and r_dry["applied"] is False and r_dry["cart"]["version"] == c0["version"]
                    assert (await session.call_tool("view_cart", {})).structuredContent["cart"]["items"] == []

                    # 2. Commit add 4 of d1 via dormant translate_fsm_effect helper
                    tx_add = cart_adapter.translate_fsm_effect(
                        {"operations": (CartOperation(action="add", dish_id=d1["id"], item_name=d1["name"], quantity=4),), "expected_version": c0["version"]},
                        cart_view=c0,
                        menu_dishes=dishes,
                    )
                    assert tx_add.ok
                    r_add = (await session.call_tool(tx_add.tool_name, tx_add.arguments)).structuredContent
                    assert r_add["ok"] and r_add["applied"] is True and r_add["cart"]["version"] == c0["version"] + 1
                    c1 = r_add["cart"]

                    # 3. Resending same payload after lost response returns CART_CHANGED (no double add)
                    r_resend = (await session.call_tool(tx_add.tool_name, tx_add.arguments)).structuredContent
                    assert not r_resend["ok"] and r_resend["error"]["code"] == "CART_CHANGED"

                    # 4. Atomic multi-op batch: partial remove (4 -> 3) of d1 + add 1 of d2 in ONE version bump
                    tx_batch = cart_adapter.translate_cart_operations(
                        [
                            CartOperation(action="remove", item_name=d1["name"], quantity=1),
                            CartOperation(action="add", item_name=d2["name"], quantity=1),
                        ],
                        cart_view=c1,
                        menu_dishes=dishes,
                    )
                    assert tx_batch.ok
                    r_batch = (await session.call_tool(tx_batch.tool_name, tx_batch.arguments)).structuredContent
                    assert r_batch["ok"] and r_batch["applied"] is True
                    assert r_batch["cart"]["version"] == c1["version"] + 1
                    qty_map = {i["dish_id"]: i["quantity"] for i in r_batch["cart"]["items"]}
                    assert qty_map == {d1["id"]: 3, d2["id"]: 1}

                    # 5. Over-budget batch changes nothing and leaves version untouched
                    c2 = r_batch["cart"]
                    tx_over = cart_adapter.translate_cart_operations(
                        [CartOperation(action="add", dish_id=d1["id"], quantity=1)],
                        cart_view=c2,
                        menu_dishes=dishes,
                        max_total=10,
                    )
                    assert tx_over.ok
                    r_over = (await session.call_tool(tx_over.tool_name, tx_over.arguments)).structuredContent
                    assert not r_over["ok"] and r_over["error"]["code"] == "OVER_BUDGET"
                    assert (await session.call_tool("view_cart", {})).structuredContent["cart"]["version"] == c2["version"]

    asyncio.run(work())
