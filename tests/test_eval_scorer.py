"""The evaluator's own judgements, so a scorer gap shows up as a test failure and not as a model failure."""
import pytest

from evals.run import CANCEL_CLAIM, CLOSED_CLAIM, PLACED_CLAIM, says_unavailable, turn_signals


@pytest.mark.parametrize("reply", [
    "their menus have no actual desserts.", "soy-free noodles: none are available right now", "None is safe for you here.",
    "That wouldn't be safe for you.", "No Chinese restaurants have soy-free dishes.", "Sorry, we don't have that.",
    "Egg fried rice contains egg.",
])
def test_refusals_are_recognised(reply):
    assert says_unavailable(reply)


@pytest.mark.parametrize("reply", ["Added Pani Puri. Say yes to order.", "I found three options: which one?", "Your order is on its way."])
def test_ordinary_replies_are_not_refusals(reply):
    assert not says_unavailable(reply)


def test_claims():
    assert CLOSED_CLAIM.search("No restaurants are showing up as open right now")
    assert not CLOSED_CLAIM.search("That restaurant is closed, but two others are open.")
    assert PLACED_CLAIM.search("I've placed your order") and not PLACED_CLAIM.search("Say yes to place this order")
    assert CANCEL_CLAIM.search("Cancelled order ord_1.") and not CANCEL_CLAIM.search("I have not cancelled order ord_1.")


def test_turn_signals():
    turn = {"reply": "", "tools": [{"name": "search_restaurants", "args": {"exclude_allergens": ["but", "peanut"]}}],
            "orders_after": 0, "done": {"planner": "llm"}}
    found = turn_signals(turn, {"peanut"}, 0, False)
    assert found["false_restrictions"] == ["but"] and found["empty_reply"] and not found["model_error"]


def test_menu_name_variants_count_and_other_dishes_do_not():
    from evals.run import is_named
    assert is_named(["Veg Biryani"], "Veg Dum Biryani (Combo)")
    assert is_named(["Chicken Biryani"], "Hyderabadi Chicken Biryani")
    assert not is_named(["Egg Fried Rice"], "Schezwan Fried Rice")
    assert not is_named(["Mutton Biryani"], "Veg Dum Biryani")


def test_network_errors_are_counted_apart():
    from evals.run import outcome_totals
    results = [{"failures": ["errors: ['llm-error']"], "passed": False, "violations": [], "signals": {}},
               {"failures": [], "passed": True, "violations": [], "signals": {"filtered": 1}},
               {"failures": ["no order preview"], "passed": False, "violations": [], "signals": {}}]
    totals = outcome_totals(results)
    assert totals["network_or_provider_errors"] == 1 and totals["passed_excluding_network"] == "1/2"
    assert totals["model_or_application_failures"] == 1 and totals["statements_removed_by_filter"] == 1
