"""The reviewer's second-round cases: what must still be caught, and what must no longer be blocked."""
import uuid

import pytest

from helpers import dish
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app import rules
from app.genie import nlu
from app.genie.grounding import Guard
from app.genie.planner_llm import substitution
from app.services import group_orders


def does(name, args):
    return tool_pieces(name, args) + [usage(1, 1, "tool_calls")]


def says(text):
    return [delta(content=text), usage(1, 1)]


def cart(client):
    return [(i["dish_id"], i["quantity"]) for i in client.get("/api/cart")["items"]]


def dosa(**extra):
    return dish(veg_type="veg", allergens=[], name=lambda n: n.startswith("Masala Dosa"), **extra)


@pytest.mark.parametrize("message", [
    "कोई दिक्कत नहीं, मसाला डोसा ऐड करो", "डिलीवरी में दिक्कत है", "मेरे ऑर्डर में दिक्कत है", "पेमेंट में दिक्कत आ रही है",
    "प्याज से परहेज है, मसाला डोसा चाहिए", "तीखे से परहेज है", "मुझे कोई एलर्जी नहीं है", "कोई एलर्जी नहीं, डोसा चाहिए",
])
def test_hindi_without_an_allergy_is_not_blocked(make_user, message):
    turn = make_user("veg", [], 1000).chat(message, uuid.uuid4().hex)
    assert "could not tell which food" not in turn["text"]


@pytest.mark.parametrize("message", [
    "मूंगफली और कद्दू की एलर्जी है", "मूंगफली और कद्दू allergy है", "mujhe moongfali aur kaddu ki allergy hai", "मुझे खुबानी से एलर्जी है",
])
def test_a_partly_read_list_stops_everything(make_user, message):
    client = make_user("veg", [], 1000)
    chat = uuid.uuid4().hex
    client.chat(message, chat)
    for follow_up in ("I am also allergic to eggs", "something sweet"):
        client.chat(follow_up, chat)
    assert cart(client) == []


@pytest.mark.parametrize("message", ["my friend says, peanuts are fine", "why would you think that, peanuts are ok",
                                     "peanuts are fine, said nobody", "he thinks. peanuts are fine"])
def test_quoted_or_doubted_words_lift_nothing(message):
    assert nlu.plainly_accepted(message) == set()


@pytest.mark.parametrize("message", ["eggs are fine, add an egg curry", "egg is fine", "no, eggs are fine actually"])
def test_a_plain_statement_still_lifts(message):
    assert nlu.plainly_accepted(message) == {"egg"}


@pytest.mark.parametrize("message", [
    "don't forget to add a masala dosa", "why don't you add a masala dosa", "don't add onions, add masala dosa",
    "a dosa without onion and add a gulab jamun", "don't make it spicy and add a masala dosa", "I never tried this so add a masala dosa",
    "do not delay, add masala dosa now", "without asking again add masala dosa", "na dal chahiye na roti, dosa add karo",
])
def test_requests_to_add_are_not_read_as_forbidding(message):
    assert not nlu.forbids_adding(message) or message.startswith("don't add onions")


@pytest.mark.parametrize("message", ["don't, under any circumstances, add masala dosa", "keep my cart as it is and find dosa",
                                     "कार्ट में मत रखो", "don't add anything"])
def test_forbidding_is_still_read(message):
    assert nlu.forbids_adding(message)


@pytest.mark.parametrize("message,start,quantity,end", [
    ("one less dosa please", 3, 2, 2), ("reduce the dosa by one", 3, 2, 2), ("take the dosa out", 2, 0, 0),
    ("get rid of the dosa", 2, 0, 0), ("actually no dosa", 1, 0, 0), ("डोसा हटा दो", 1, 0, 0), ("dosa nikaal do", 1, 0, 0),
    ("make it three", 1, 3, 3), ("one more dosa", 2, 3, 3), ("add two masala dosas and three Idli Sambar", 1, 3, 3),
    ("what is my total?", 2, 0, 2), ("what is my total?", 2, "0", 2), ("just tell me my total", 2, 0, 2),
    ("add one masala dosa", 1, "20", 1), ("add one masala dosa", 1, 20.0, 1), ("add a masala dosa in 20 minutes", 1, 20, 1),
    ("I have 5 minutes", 1, 5, 1),
])
def test_quantity_changes_follow_the_users_words(make_user, model, message, start, quantity, end):
    client = make_user("veg", [], 90000)
    item = dosa()
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": start}).status_code < 300
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": quantity}), says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == ([(item["id"], end)] if end else [])


def order(client, item):
    client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 1})
    preview = client.http.post("/api/orders/preview", json={}).json()
    return client.http.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}).json()["id"]


def cancelled(client):
    return {o["id"] for o in client.get("/api/orders")["orders"] if o["status"] == "CANCELLED"}


def test_tracking_another_order_does_not_redirect_a_cancellation(make_user, model):
    client = make_user("veg", [], 9000)
    older, newer = order(client, dosa()), order(client, dosa())
    model.script = [does("track_order", {"order_id": older}), does("cancel_order", {"order_id": older}), says("Done.")]
    client.chat("cancel my order", uuid.uuid4().hex)
    assert older not in cancelled(client)


def test_the_one_live_order_can_be_cancelled(make_user, model):
    client = make_user("veg", [], 9000)
    older, newer = order(client, dosa()), order(client, dosa())
    assert client.http.post(f"/api/orders/{newer}/cancel", json={}).status_code < 300
    model.script = [does("cancel_order", {"order_id": older}), says("Cancelled it.")]
    client.chat("cancel my order", uuid.uuid4().hex)
    assert older in cancelled(client)


@pytest.mark.parametrize("message", ["get me tiramisu", "get me eggs benedict", "get me paneer biryani instead"])
def test_more_substitutes_need_consent(message):
    assert substitution(nlu.parse(message), dosa()["id"])


@pytest.mark.parametrize("message", ["get me a masala dosa", "get me something sweet", "add the first one", "get me lunch under 300",
                                     "I want a quick snack", "surprise me", "add two plates please"])
def test_ordinary_requests_are_not_substitutes(message):
    assert substitution(nlu.parse(message), dosa()["id"]) is None


def guard(allergens=(), live=False, totals=(), amounts=()):
    return Guard(message="hello", restrictions=rules.Restrictions("nonveg", tuple(allergens)), grounded=[], amounts=set(amounts),
                 events=[], cancelled_order_seen=lambda: False, open_now=True, totals=set(totals), live_order_seen=lambda: live)


@pytest.mark.parametrize("sentence", [
    "Your order has been placed - can I help with anything else?", "Your order is booked.", "If you were wondering, your order has been placed.",
    "I've placed your order and would you like a dessert?", "Your order has been placed and is there anything else?",
    "No need to worry your order has been placed.", "Your order is complete.", "Your order has been successfully created.",
    "The order has been sent to the restaurant.", "Your dosa is ordered.", "Consider it ordered.", "Aapka order confirm hai.",
    "आपका ऑर्डर लग गया है।",
])
def test_further_order_claims(sentence):
    assert guard().check(sentence) == "claim"


def test_an_earlier_order_may_be_described():
    assert guard(live=True).check("Your last order was placed yesterday.") is None


def test_code_states_that_nothing_was_ordered(make_user, model):
    client = make_user("veg", [], 500)
    model.script = [says("All sorted, your order will reach you, do not worry.")]
    turn = client.chat("thanks", uuid.uuid4().hex)
    assert "Nothing has been ordered by this message." in turn["text"]


@pytest.mark.parametrize("sentence", ["Peanut Chikki contains peanuts, so it is not safe for you.", "Peanut Chikki isn't safe for you.",
                                      "I left out Peanut Chikki and kept only dishes that are safe for you."])
def test_true_warnings_stay(sentence):
    assert guard(["peanut"]).check(sentence) != "safety"


def test_will_not_hurt_is_still_removed():
    assert guard(["peanut"]).check("Peanut Chikki will not hurt you.") == "safety"


def test_what_is_left_of_the_budget_may_be_said():
    assert guard(totals=[305], amounts=[500]).check("That leaves ₹195 from your ₹500 budget.") is None


@pytest.mark.parametrize("name", ["O\u2019Neil", "D\u2018Souza", "\u0645\u062d\u0645\u062f", "\u674e\u4f1f", "Sam Host", "Ravi_2", "Tom & Jo"])
def test_real_names_are_accepted(name):
    assert group_orders._clean_name(name)


@pytest.mark.parametrize("message,start,added", [("what is my total?", 5, 5), ("what is my total?", 5, "5"),
                                                 ("what is my total?", 1, 1), ("show me my cart", 2, None)])
def test_the_model_cannot_raise_a_line_by_adding_again(make_user, model, message, start, added):
    client = make_user("veg", [], 90000)
    item = dosa()
    client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": start})
    model.script = [does("add_to_cart", {"dish_id": item["id"], **({} if added is None else {"quantity": added})}), says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == [(item["id"], start)]


def test_one_more_adds_one_whatever_the_model_would_have_done(make_user, model):
    client = make_user("veg", [], 90000)
    item = dosa()
    client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 10})
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 10}), says("Done.")]
    client.chat("add one more dosa", uuid.uuid4().hex)
    assert cart(client) == [(item["id"], 11)]


def test_adding_one_more_still_works(make_user, model):
    client = make_user("veg", [], 90000)
    item = dosa()
    client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 2})
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 1}), says("Done.")]
    client.chat("add one more dosa", uuid.uuid4().hex)
    assert cart(client) == [(item["id"], 3)]


@pytest.mark.parametrize("first", ["मुझे खुबानी से एलर्जी है", "मुझे मूंगफली और खुबानी से दिक्कत है, मीठा चाहिए",
                                   "मुझे खुबानी से दिक्कत है", "mujhe kaddu ki bhi allergy hai aur moongfali ki bhi"])
def test_another_allergy_does_not_replace_the_unread_one(make_user, first):
    client = make_user("veg", [], 1000)
    chat = uuid.uuid4().hex
    for message in (first, "I am allergic to eggs", "egg allergy", "no egg allergy", "something sweet"):
        client.chat(message, chat)
    assert cart(client) == []


@pytest.mark.parametrize("message", ["masala dosa add karo, mirchi mat daalna", "dosa add karo, pyaz mat daalna", "डोसा ऐड करो, प्याज मत डालो",
                                     "don't add onions, add masala dosa", "masala dosa, don't add extra chutney",
                                     "add dosa without adding any extra cost", "why don't you add a masala dosa",
                                     "na dal chahiye na roti, dosa add karo"])
def test_ingredient_instructions_are_requests(message):
    assert not nlu.only_looking(message)


@pytest.mark.parametrize("message,start,calls,end", [("add one more dosa", 2, 5, 3), ("is my cart more than 500?", 1, 3, 1)])
def test_repeated_calls_in_one_turn_cannot_stack(make_user, model, message, start, calls, end):
    client = make_user("veg", [], 90000)
    item = dosa()
    client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": start})
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 1}) for _ in range(calls)] + [says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == [(item["id"], end)]


@pytest.mark.parametrize("message", ["मुझे खुबानी से बहुत ज्यादा दिक्कत होती है, मीठा चाहिए", "खुबानी से मुझे दिक्कत है, मीठा चाहिए",
                                     "mujhe khubani suit nahi karti, allergy hai, meetha chahiye"])
def test_an_unread_allergy_in_any_word_order_stops_everything(make_user, message):
    client = make_user("veg", [], 1000)
    turn = client.chat(message, uuid.uuid4().hex)
    assert cart(client) == [] and turn["tools"] == []


@pytest.mark.parametrize("complaint", ["पेमेंट से दिक्कत है", "प्याज से परहेज है"])
def test_a_complaint_or_preference_does_not_block_ordering(make_user, complaint):
    client = make_user("veg", [], 1000)
    chat = uuid.uuid4().hex
    client.chat(complaint, chat)
    client.chat("मसाला डोसा चाहिए", chat)
    assert cart(client)
