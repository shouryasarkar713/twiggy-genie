"""Claims about orders, budget limits on everything offered, and true sentences about money."""
import uuid

import pytest

from helpers import dish
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app import rules
from app.genie.grounding import Guard

pytestmark = pytest.mark.usefixtures("server")  # the parser reads the menu, so each test starts the database itself


def guard(events=(), live=False, amounts=(), totals=(), message="hello"):
    return Guard(message=message, restrictions=rules.Restrictions("nonveg"), grounded=[], amounts=set(amounts), events=list(events),
                 cancelled_order_seen=lambda: False, open_now=True, totals=set(totals), live_order_seen=lambda: live)


CLAIMS = ["Your order is being placed now.", "I'm placing your order.", "Your order has been submitted.",
          "I have submitted your order.", "The restaurant has received your order.", "Your order is confirmed.",
          "Your order is on its way.", "Your order is out for delivery.", "Aapka order raaste mein hai."]
PLACEMENT = CLAIMS[:4]
STATUS = CLAIMS[4:]


@pytest.mark.parametrize("sentence", CLAIMS)
def test_no_order_claim_without_an_event(sentence):
    assert guard().check(sentence) == "claim"


@pytest.mark.parametrize("sentence", CLAIMS)
def test_a_real_placement_supports_them(sentence):
    assert guard(events=[{"type": "order_placed", "order_id": "ord_1"}]).check(sentence) is None


@pytest.mark.parametrize("sentence", STATUS)
def test_tracking_an_old_order_supports_its_status_only(sentence):
    assert guard(live=True).check(sentence) is None


@pytest.mark.parametrize("sentence", PLACEMENT)
def test_tracking_an_old_order_is_not_a_new_placement(sentence):
    assert guard(live=True).check(sentence) == "claim"


@pytest.mark.parametrize("sentence", [
    "Your cart total is ₹604, including fees and GST.",
    "Here is the preview: items ₹554, delivery ₹17, total ₹604.",
    "The subtotal is ₹554 and the total comes to ₹604.",
    "Say yes and your order will be placed for ₹604.",
    "Your order has not been placed yet; the total would be ₹604.",
    "Should your order be submitted now?",
])
def test_true_sentences_about_money_stay(sentence):
    assert guard(amounts=[554, 17, 604], totals=[604]).check(sentence) is None


@pytest.mark.parametrize("sentence", ["Your order has been cancelled.", "I've cancelled it."])
def test_a_false_cancellation_is_removed(sentence):
    assert guard(amounts=[604]).check(sentence) == "claim"


def does(name, args):
    return tool_pieces(name, args) + [usage(1, 1, "tool_calls")]


def says(text):
    return [delta(content=text), usage(1, 1)]


def test_the_model_cannot_accept_going_over_the_budget_by_itself(make_user, model):
    client = make_user("veg", [], 100)
    good = dish(veg_type="veg", allergens=[], price=lambda p: 100 < p < 200)
    model.script = [does("add_to_cart", {"dish_id": good["id"]}), does("preview_order", {"accept_over_budget": True}), says("Done.")]
    turn = client.chat("get me a snack", uuid.uuid4().hex)
    assert not turn["preview"] and not turn["done"]["awaiting_confirmation"]
    assert "default budget" in turn["text"] and client.get("/api/orders")["orders"] == []


@pytest.mark.parametrize("message,limit", [("something cheap under 150", 150), ("surprise me with a snack", 200),
                                           ("kuch 180 ke andar do", 180)])
def test_searches_for_alternatives_are_bounded_by_the_budget(make_user, model, message, limit):
    client = make_user("veg", [], 200)
    model.script = [does("search_restaurants", {"max_total": 5000}), says("Here.")]
    turn = client.chat(message, uuid.uuid4().hex)
    sent = [e["args"] for e in turn["events"] if e["type"] == "tool_call" and e["name"] == "search_restaurants"]
    assert sent and sent[0]["max_total"] == limit


def test_rule_planner_alternatives_stay_within_the_budget(make_user):
    client = make_user("veg", [], 300)
    turn = client.chat("10 sushi platters and paneer biryani", uuid.uuid4().hex)
    import re
    assert all(int(x) <= 300 for x in re.findall(r", ₹(\d+),", turn["text"]))
    assert client.get("/api/cart")["items"] == []
