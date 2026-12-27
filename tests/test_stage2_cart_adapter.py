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
