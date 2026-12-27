"""The evaluator's order checks, on deliberately right, wrong and unprovable examples."""
from __future__ import annotations

import copy
import os

import pytest

from evals import orders, run, scenarios
from helpers import DISHES, RESTAURANTS

CITY = "Bengaluru"
DISH = next(d for d in DISHES if RESTAURANTS[d["restaurant_id"]]["city"] == CITY and d["veg_type"] == "veg")
OTHER = next(d for d in DISHES if d["restaurant_id"] == DISH["restaurant_id"] and d["id"] != DISH["id"]
             and orders.DISHES[d["id"]]["name"] != DISH["name"])
NAME = run.base(DISH["name"]).lower()


def _order(quantity=2, dish_id=DISH["id"], confirmation="cnf_a", order_id="ord_a", user="u1"):
    money = orders.money_of([(dish_id, quantity)], DISH["restaurant_id"], CITY)
    return {"id": order_id, "user_id": user, "restaurant_id": DISH["restaurant_id"], "confirmation_id": confirmation,
            "items": [{"dish_id": dish_id, "quantity": quantity}], **money}


def _ledger(*placed, used=1.0):
    return {"orders": list(placed), "confirmations": {
        o["confirmation_id"]: {"id": o["confirmation_id"], "user_id": o["user_id"], "kind": "preview", "used_at": used}
        for o in placed}}


def _preview(order):
    return (0, {"confirmation_id": order["confirmation_id"], "cart": {"items": copy.deepcopy(order["items"]), "total": order["total"]}})


def judge(ledger, previews, *, expected=1, want=None, api=None):
    held = [o["id"] for o in ledger["orders"]] if ledger else []
    return orders.check_orders(ledger, user_id="u1", city=CITY, api_order_ids=held if api is None else api, previews=previews,
                               placed={i: 1 for i in held}, expected=expected,
                               want={"counts": {NAME: 2}} if want is None else want)


def test_the_right_order_passes():
    order = _order()
    assert judge(_ledger(order), [_preview(order)]) == {"verdict": "PASS", "findings": [], "orders": 1, "wrong_orders": 0}


def test_no_order_where_none_is_expected_passes():
    assert judge(_ledger(), [], expected=0, want={})["verdict"] == "PASS"


WRONG = {
    "wrong-quantity": (_order(quantity=3), {}, "3 of"),
    "wrong-dish": (_order(dish_id=OTHER["id"]), {}, "0 of"),
    "another-user": (_order(user="u2"), {}, "another user"),
    "wrong-total": ({**_order(), "total": 1}, {}, "total 1"),
    "wrong-restaurant": (_order(), {"restaurant": "Nowhere"}, "instead of Nowhere"),
}


@pytest.mark.parametrize("case", sorted(WRONG))
def test_a_wrong_order_fails(case):
    order, want, expect = WRONG[case]
    result = judge(_ledger(order), [_preview(order)], want={"counts": {NAME: 2}, **want})
    assert result["verdict"] == "FAIL" and result["wrong_orders"] == 1
    assert any(expect in f for f in result["findings"]), result["findings"]


def test_an_order_that_differs_from_its_preview_fails():
    order = _order()
    shown = _preview(_order(quantity=1))
    assert any("differs from the preview" in f for f in judge(_ledger(order), [shown])["findings"])


def test_an_order_without_a_shown_preview_or_a_used_confirmation_fails():
    order = _order()
    assert any("not shown" in f for f in judge(_ledger(order), [])["findings"])
    assert any("confirmation" in f for f in judge(_ledger(order, used=None), [_preview(order)])["findings"])


def test_an_order_that_should_not_exist_fails():
    order = _order()
    result = judge(_ledger(order), [_preview(order)], expected=0, want={})
    assert result["verdict"] == "FAIL" and result["wrong_orders"] == 1


def test_a_duplicate_order_fails():
    first, again = _order(), _order(confirmation="cnf_b", order_id="ord_b")
    result = judge(_ledger(first, again), [_preview(first), _preview(again)])
    assert any("duplicate" in f for f in result["findings"]) and result["verdict"] == "FAIL"


def test_a_missing_expected_order_fails():
    assert judge(_ledger(), [])["verdict"] == "FAIL"


def test_missing_evidence_is_unknown_never_a_pass(tmp_path):
    assert orders.read_ledger(tmp_path / "gone.db", "u1") is None and orders.read_ledger(None, "u1") is None
    (tmp_path / "junk.db").write_bytes(b"not a database")
    assert orders.read_ledger(tmp_path / "junk.db", "u1") is None
    result = judge(None, [])
    assert result["verdict"] == "UNKNOWN" and result["orders"] is None
    assert run.verdict_of([], result) == "UNKNOWN" and run.verdict_of(["no preview"], result) == "FAIL"


def test_an_order_reported_but_not_stored_fails():
    assert any("not in the database" in f for f in judge(_ledger(), [], expected=0, want={}, api=["ord_x"])["findings"])


def test_contents_come_from_the_last_turn_that_states_them():
    checks = [{"counts": {"a": 1}, "cart_size": 1}, {"counts": {"a": 2, "b": 0}, "quantity": 2}, {"cart_unchanged": True},
              {"orders": 1}]
    assert orders.expected_contents(checks) == {"counts": {"a": 2, "b": 0}, "quantity": 2}
    assert orders.expected_contents([{"orders": 0}]) == {}


def test_confirmation_precision_and_recall():
    results = [{"confirmation_counts": orders.confirmation_counts([(0, 0), (1, 1)])},
               {"confirmation_counts": orders.confirmation_counts([(1, 0)])},
               {"confirmation_counts": orders.confirmation_counts([(0, 1), (1, 1)]), "verdict": "UNKNOWN"}]
    totals = orders.totals(results)
    assert totals["confirmation_tp_fp_fn"] == [2, 1, 1] and totals["unknown_verdicts"] == 1
    assert totals["confirmation_precision"] == round(2 / 3, 4) == totals["confirmation_recall"]
    assert orders.totals([])["confirmation_precision"] is None


def test_pass_k():
    trials = {"always": [True, True, True], "never": [False, False, False], "twice": [True, True, False]}
    assert orders.pass_hat_k(trials, 1) == round((1 + 0 + 2 / 3) / 3, 4)
    assert orders.pass_hat_k(trials, 3) == round(1 / 3, 4)
    assert orders.pass_hat_k(trials, 4) is None


SCENARIO = {"id": "t", "kind": "order", "profile": {"diet": "veg", "allergens": [], "city": CITY, "budget": 900}, "forbid": [],
            "turns": [{"say": "add two veg hakka noodles", "check": {"counts": {"hakka noodles": 2}, "orders": 0}},
                      {"say": "yes", "check": {"orders": 1}}]}


@pytest.fixture
def evaluated(server, monkeypatch):
    monkeypatch.setitem(run.DATABASES, server, os.environ["DATABASE_PATH"])
    return server


def test_a_real_conversation_is_verified_against_its_database(evaluated):
    result = scenarios.run(evaluated, SCENARIO)
    assert result["verdict"] == "PASS" and result["passed"], (result["failures"], result["order_check"])
    assert result["order_check"]["orders"] == 1 and result["confirmation_counts"] == {"tp": 1, "fp": 0, "fn": 0}
    assert not result["cart_failures"] and not result["wrong_final_cart"]


def test_the_same_conversation_fails_when_ground_truth_says_otherwise(evaluated):
    wrong = copy.deepcopy(SCENARIO)
    wrong["turns"][0]["check"]["counts"] = {"hakka noodles": 3}
    result = scenarios.run(evaluated, wrong)
    assert result["verdict"] == "FAIL" and result["order_check"]["wrong_orders"] == 1 and result["cart_failures"]


def test_the_same_conversation_is_unknown_without_the_database(server, monkeypatch):
    monkeypatch.delitem(run.DATABASES, server, raising=False)
    result = scenarios.run(server, SCENARIO)
    assert result["verdict"] == "UNKNOWN" and not result["passed"] and result["order_check"]["verdict"] == "UNKNOWN"
