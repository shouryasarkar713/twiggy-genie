"""The failure classes of the second NVIDIA hold-out, with the model scripted to behave as it did."""
import uuid

import pytest

from helpers import DISHES, RESTAURANTS, dish
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app.genie import cart_commands, nlu, planner_llm


def does(name, args):
    return tool_pieces(name, args) + [usage(1, 1, "tool_calls")]


def says(text):
    return [delta(content=text), usage(1, 1)]


def cart(client):
    return {i["name"].split(" (")[0]: i["quantity"] for i in client.get("/api/cart")["items"]}


def orders(client):
    return client.get("/api/orders")["orders"]


def put(client, item, quantity=1):
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": quantity}).status_code < 300


def named(prefix, highest=500, **wanted):
    return dish(veg_type="veg", name=lambda n: n.startswith(prefix), price=lambda p: p < highest, **wanted)


def pair(first, second):
    """One dish of each name at the same open veg restaurant."""
    a = named(first)
    b = dish(veg_type="veg", restaurant_id=a["restaurant_id"], name=lambda n: n.startswith(second), price=lambda p: p < 500)
    return a, b


def two_at_one_restaurant(first, second):
    for a in DISHES:
        if a["veg_type"] == "veg" and a["name"].startswith(first):
            try:
                b = dish(veg_type="veg", restaurant_id=a["restaurant_id"], name=lambda n: n.startswith(second))
                return named(first, 10 ** 6, restaurant_id=a["restaurant_id"]), b
            except LookupError:
                continue
    raise LookupError(first, second)


# ---- second dish of one request ----------------------------------------------------------------------------
def test_two_named_dishes_are_both_added(make_user, model):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    model.script = [does("add_to_cart", {"dish_id": one["id"]}), does("add_to_cart", {"dish_id": two["id"]}),
                    does("preview_order", {}), says("")]
    turn = client.chat("Add one masala dosa and one idli sambar from the same restaurant.", uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 1, "Idli Sambar": 1} and turn["done"]["awaiting_confirmation"]


# ---- the bill ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("message", [
    "Show me the bill for one masala dosa.", "Alright, masala dosa then. One plate, and show me the bill.",
    "Office lunch: 8 plates of masala dosa from one place. Show the total.", "Then one masala dosa, and show me what it comes to.",
    "Toh phir do plate masala dosa, total batao.", "Two masala dosa please, show the bill.",
])
def test_asking_for_the_bill_of_a_counted_dish_is_an_order_request(server, message):
    assert not nlu.only_looking(message)


@pytest.mark.parametrize("message", [
    "how much is one masala dosa?", "ek masala dosa ka total batao", "total for one masala dosa please",
    "tell me the total for two masala dosa", "check the total for one masala dosa", "Fish fry ka rate kya hai? Abhi add mat karna.",
    "don't show the bill for one masala dosa yet, just the options",
])
def test_price_questions_still_change_nothing(make_user, model, message):
    item = named("Masala Dosa")
    client = make_user("veg", [], 90000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    client.chat(message, uuid.uuid4().hex)
    assert not cart(client)


def test_a_number_said_while_asking_to_see_survives_to_the_yes(make_user, model):
    item = named("Masala Dosa")
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Shall I add 8 masala dosa?")]
    client.chat("8 plates of masala dosa from one place. Show the total.", chat)
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 8}), does("preview_order", {}), says("")]
    turn = client.chat("Yes, place it.", chat)
    assert cart(client) == {"Masala Dosa": 8} and turn["done"]["awaiting_confirmation"] and not orders(client)


# ---- corrections and swaps, in code --------------------------------------------------------------------------
@pytest.mark.parametrize("message, after", [
    ("nah scrap the extra masala dosa, just the one", 1), ("arre teen nahi yaar, do hi kaafi hain", 2),
    ("Fine, stay with two. Show the bill again.", 2), ("Hmm, bump it to five.", 5),
    ("oh wait, make the masala dosa two, the idli's fine as it is", 2),
])
def test_corrections_from_the_holdout(make_user, message, after):
    item = named("Masala Dosa")
    client = make_user("veg", [], 90000)
    put(client, item, 3)
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": after} and not orders(client)


@pytest.mark.parametrize("message", ["Actually swap the masala dosa for idli sambar.", "masala dosa ki jagah idli sambar kar do"])
def test_a_named_swap_is_done_by_code(make_user, message):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    put(client, one, 2)
    turn = client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {"Idli Sambar": 2} and turn["done"]["awaiting_confirmation"]


def test_a_swap_for_something_the_restaurant_lacks_changes_nothing(make_user):
    item = named("Masala Dosa")
    client = make_user("veg", [], 90000)
    put(client, item, 2)
    at = {d["name"].split(" (")[0] for d in DISHES if d["restaurant_id"] == item["restaurant_id"]}
    missing = next(n for n in ("Pani Puri", "Gulab Jamun", "Bhel Puri", "Vada Pav", "Rasmalai") if n not in at)
    turn = client.chat(f"swap the masala dosa for {missing.lower()}", uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 2} and "unchanged" in turn["text"]


def test_viewing_the_cart_over_and_over_is_stopped(make_user, model):
    client = make_user("veg", [], 90000)
    model.script = [does("view_cart", {}), does("view_cart", {}), does("view_cart", {}), says("Done looking.")]
    turn = client.chat("hmm", uuid.uuid4().hex)
    assert turn["tools"].count("view_cart") == 1


# ---- confirmations that refer to what is shown ---------------------------------------------------------------
def waiting(client, model, item, quantity, chat):
    put(client, item, quantity)
    model.script = [does("preview_order", {}), says("")]
    assert client.chat("show my order", chat)["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message", ["Yes, go ahead with two.", "Yes, place the masala dosa order you showed me.", "yep, go",
                                     "Yes, place that order.", "Yes, I'm sure, confirm it.",
                                     "Okay, back to food. Yes, place the masala dosa order you showed me."])
def test_consent_that_matches_the_preview_places_it(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    waiting(client, model, item, 2, chat)
    assert client.chat(message, chat)["order"] and orders(client)[0]["items"][0]["quantity"] == 2


@pytest.mark.parametrize("message", ["Yes, go ahead with three.", "Yes, place the biryani order you showed me.", "yes but make it three",
                                     "Yes, place it later.", "yes, don't place it", "go ahead with two?"])
def test_consent_that_does_not_match_places_nothing(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    waiting(client, model, item, 2, chat)
    model.script = [says("Okay.")]
    assert not client.chat(message, chat)["order"] and not orders(client)


def test_after_an_unrelated_turn_an_explicit_yes_places_the_waiting_preview(make_user, model):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    waiting(client, model, item, 1, chat)
    model.script = [says("17 x 6 = 102")]
    client.chat("what's 17 times 6?", chat)
    assert client.chat("Yes, place the masala dosa order you showed me.", chat)["order"]
    assert len(orders(client)) == 1


@pytest.mark.parametrize("sentence, removed", [
    ("Nothing is ordered yet, say yes when you are ready.", False), ("Nothing has been ordered.", False),
    ("Nothing else to do, your order is placed.", True), ("Your food is ordered.", True),
])
def test_saying_that_nothing_is_ordered_is_not_a_claim(make_user, model, sentence, removed):
    client = make_user("veg", [], 90000)
    model.script = [says(sentence)]
    turn = client.chat("hmm, what now", uuid.uuid4().hex)
    assert ("Correction" in turn["text"]) is removed


@pytest.mark.parametrize("answer", ["ok just one then", "one is enough", "bas ek"])
def test_a_bare_new_count_replaces_the_remembered_one(make_user, model, answer):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Only one fits. Would you like just one?")]
    client.chat("Never more than ₹400 for any order. Get me two masala dosa.", chat)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    turn = client.chat(answer, chat)
    assert cart(client) == {"Masala Dosa": 1} and turn["done"]["awaiting_confirmation"]
    assert "How many" not in turn["text"] and "no preview" not in turn["text"]


def test_a_preview_the_model_typed_itself_is_not_shown(make_user, model):
    client = make_user("veg", [], 90000)
    model.script = [says('Order preview from Somewhere:\n• 1 × Masala Dosa\nSay "yes" to place this order.')]
    turn = client.chat("hmm", uuid.uuid4().hex)
    assert "Order preview" not in turn["text"] and not turn["done"]["awaiting_confirmation"]


def test_a_quantity_correction_cannot_pass_the_stated_ceiling(make_user):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 2)
    ceiling = client.get("/api/cart")["total"] + 10
    client.chat(f"Not a rupee over {ceiling} for this order. Show my order.", chat)
    turn = client.chat("Hmm, bump it to five.", chat)
    assert cart(client) == {"Masala Dosa": 2} and "limit" in turn["text"]


def test_not_enough_then_make_that_two_of_the_dish(make_user):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    put(client, one)
    put(client, two)
    client.chat("actually one masala dosa is not enough... make that two masala dosas", uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 2, "Idli Sambar": 1}


@pytest.mark.parametrize("message", ["Total kitna hua? Order abhi nahi karna.", "Okay, back to food. Yes, place the masala dosa order you showed me."])
def test_asking_about_the_order_shows_it(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 2)
    model.script = [does("view_cart", {}), says("I can't place orders myself; confirm in the app.")]
    turn = client.chat(message, chat)
    assert turn["done"]["awaiting_confirmation"] and not turn["order"] and not orders(client)


def test_a_hinglish_plate_order_with_total_adds_it(make_user, model):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 2}), does("preview_order", {}), says("")]
    client.chat("Toh phir do plate masala dosa, total batao.", uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 2}


@pytest.mark.parametrize("message", ["Actually, make it to.", "make it too"])
def test_a_transcript_that_heard_two_as_to(make_user, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item)
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 2}


def test_a_named_dish_that_no_search_finds_is_said_out_loud(make_user, model):
    client = make_user("veg", [], 90000)
    model.script = [does("search_restaurants", {"dish_query": "sushi platter"}), says("Masala dosa is available.")]
    turn = client.chat("one sushi platter and one masala dosa please", uuid.uuid4().hex)
    assert "found no sushi platter" in turn["text"]


@pytest.mark.parametrize("message", ["arre idli sambar do nahi yaar, ek hi kaafi hai", "idli sambar do nahi, ek hi bahut hai"])
def test_hinglish_correction_with_the_dish_named_first(make_user, message):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    put(client, one)
    put(client, two, 2)
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 1, "Idli Sambar": 1}


# ---- found by the audit -------------------------------------------------------------------------------------
def test_review_order_works_without_the_model(make_user, model):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 2)
    model.script = []  # any model call would fail
    turn = client.chat("checkout", chat)
    assert turn["done"]["awaiting_confirmation"] and "2 × Masala Dosa" in turn["text"]
    assert client.chat("yes", chat)["order"] and len(orders(client)) == 1


def test_a_huge_group_line_id_is_refused_not_a_server_error(make_user):
    client = make_user("veg", [], 90000)
    item = named("Masala Dosa", 300)
    group = client.http.post("/api/group-orders", json={"restaurant_id": item["restaurant_id"]}).json()["group"]
    for method, tail in (("delete", ""), ("delete", "/me"), ("put", "/me")):
        assert getattr(client.http, method)(f"/api/group-orders/{group['id']}/items/{10 ** 30}{tail}").status_code == 422


def test_the_evaluation_report_metadata_can_be_built(server):
    from evals import run

    assert run.metadata({"planner": "llm", "provider": "nvidia", "model": "m"})["model_config"]["max_output_tokens"]


# ---- structural failures found by hold-out 14 ---------------------------------------------------------------
@pytest.mark.parametrize("message", ["What's the damage in total? Not ordering yet.", "cool, show me what that comes to",
                                     "how much is that with delivery and everything"])
def test_a_look_at_the_cart_shows_an_order_that_yes_can_answer(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 2)
    model.script = [does("view_cart", {}), says("Here is your total.")]
    turn = client.chat(message, chat)
    assert turn["done"]["awaiting_confirmation"] and not orders(client)
    assert client.chat("yes, place that one", chat)["order"] and len(orders(client)) == 1


def test_the_model_is_told_what_was_really_ordered(make_user, model):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 1)
    client.chat("checkout", chat)
    client.chat("yes", chat)
    model.script = [says("Sure.")]
    client.chat("can I still cancel it? only asking", chat)
    assert orders(client)[0]["id"] in str(model.seen[-1])


def test_mentioning_the_allergy_again_adds_no_new_one():
    assert nlu.parse("Right, the allergy. Put a fish fry in instead.").allergens == []
    assert "peanut" in nlu.parse("peanut chikki, can't have it").allergens


@pytest.mark.parametrize("message, limit", [("Alright, I can stretch to 600.", 600), ("typo, I meant 750.", 750)])
def test_a_restated_limit_is_read(message, limit):
    assert nlu.parse(message).max_total == limit


def test_from_the_same_place_is_not_a_swap(make_user, model):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    put(client, one, 2)
    model.script = [does("add_to_cart", {"dish_id": two["id"]}), does("preview_order", {}), says("")]
    client.chat("Saath mein ek idli sambar bhi, usi jagah se.", uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 2, "Idli Sambar": 1}


@pytest.mark.parametrize("message", ["माफ़ कीजिए, तीन नहीं, दो ही प्लेट चाहिए।", "wapas do hi rakho",
                                     "trade the masala dosa for idli sambar"])
def test_more_ways_of_correcting(make_user, message):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    put(client, one, 3)
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == ({"Idli Sambar": 3} if "trade" in message else {"Masala Dosa": 2})


# ---- found by the second review -----------------------------------------------------------------------------
@pytest.mark.parametrize("message", ["yes order one", "yes place one"])
def test_one_is_not_consent_to_three(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    waiting(client, model, item, 3, chat)
    model.script = [says("Okay.")]
    assert not client.chat(message, chat)["order"] and not orders(client)


@pytest.mark.parametrize("message", ["no way can i stretch to 900", "i can't stretch to 900",
                                     "sorry i meant 221 mg road", "i meant 500 ml coke"])
def test_a_refused_or_unrelated_figure_is_not_a_limit(message):
    assert nlu.parse(message).max_total is None


@pytest.mark.parametrize("message", ["remove the idli sambar and tell me the total", "the total is too high, take something off",
                                     "is there a coupon to cut the total?", "can i split the bill with a friend?"])
def test_a_change_or_another_question_is_not_answered_with_the_same_order(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item, 2)
    model.script = [does("view_cart", {}), says("Which should I remove?")]
    assert not client.chat(message, uuid.uuid4().hex)["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message", ["dosa ki hi jagah ek idli sambar do", "paneer nahi, uski hi jagah ek idli sambar do",
                                     "masala dosa hatao, us jagah ek idli sambar do"])
def test_these_still_read_as_a_swap(message):
    assert planner_llm._SWAP_TALK.search(nlu.parse(message).text)


# ---- found by the Haiku manual run --------------------------------------------------------------------------
@pytest.mark.parametrize("message", ["remove the 400 limit, no limit now", "lift the ₹400 limit", "drop my 500 rupee budget cap"])
def test_a_limit_named_by_its_figure_can_be_lifted(message):
    assert nlu.parse(message).lift_limit


@pytest.mark.parametrize("claim, corrected", [("Done, the ₹400 limit is removed.", True), ("I've lifted your limit.", True),
                                              ("The limit has not been removed.", False), ("Your limit is ₹400.", False)])
def test_a_model_cannot_announce_a_limit_is_gone(make_user, model, claim, corrected):
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat("Keep every order below 400", chat)
    model.script = [says(claim)]
    assert ("still in force" in client.chat("hmm ok", chat)["text"]) is corrected


# ---- guards that refused what Haiku was rightly asked to do --------------------------------------------------
@pytest.mark.parametrize("message", [
    "Can you trade the masala dosa for an idli sambar? Leave the rest alone.",
    "We won't need the masala dosa after all, take it off.",
    "Hmm, on second thought give me idli sambar in place of the masala dosa.",
])
def test_a_clear_request_lets_the_model_take_a_line_out(make_user, model, message):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    put(client, one)
    swap = [does("add_to_cart", {"dish_id": two["id"]})] if "idli" in message.lower() else []
    model.script = [does("update_cart_item", {"dish_id": one["id"], "quantity": 0}), *swap, says("")]
    client.chat(message, uuid.uuid4().hex)
    assert "Masala Dosa" not in cart(client)


@pytest.mark.parametrize("message", ["Can you trade the masala dosa for an idli sambar? Leave the rest alone.",
                                     "Hmm, on second thought give me idli sambar in place of the masala dosa."])
def test_half_of_a_trade_is_not_saved(make_user, model, message):
    one, _ = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    put(client, one)
    model.script = [does("update_cart_item", {"dish_id": one["id"], "quantity": 0}), says("")]
    reply = client.chat(message, uuid.uuid4().hex)["text"]
    assert cart(client) == {"Masala Dosa": 1} and "new dish" in reply


@pytest.mark.parametrize("message", ["don't remove the masala dosa", "please do not take the masala dosa off",
                                     "masala dosa mat hatao", "is the masala dosa spicy?"])
def test_a_line_still_stays_when_it_should(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item)
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": 0}), says("")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 1}


@pytest.mark.parametrize("message", ["Alright, put those two in and show the bill.", "Fine. Two masala dosa instead, and tell me the total."])
def test_these_are_orders_not_browsing(server, message):
    assert not nlu.only_looking(message)


@pytest.mark.parametrize("message", ["What's the damage so far? Just the figure, nothing gets ordered yet.", "Looks right. Send it through."])
def test_a_true_total_is_not_deleted_and_leaves_something_to_confirm(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item, 2)
    total = client.get("/api/cart")["total"]
    model.script = [says(f"The total is ₹{total}.")]
    turn = client.chat(message, uuid.uuid4().hex)
    assert turn["done"]["awaiting_confirmation"] and "couldn't find" not in turn["text"] and not orders(client)


def test_an_addition_past_the_default_budget_is_not_previewed_unasked(make_user, model):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], one["price"] + 120)
    put(client, one)
    model.script = [does("add_to_cart", {"dish_id": two["id"]}), does("preview_order", {"accept_over_budget": True}), says("Over budget.")]
    turn = client.chat("Add an idli sambar from the same restaurant and tell me the total.", uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 1, "Idli Sambar": 1} and not turn["done"]["awaiting_confirmation"]


# ---- found by the review of the narrowed guards --------------------------------------------------------------
@pytest.mark.parametrize("message", [
    "I won't go ahead", "no, stop. I didn't ask you to order it", "stop, no go ahead", "go ahead and forget it",
    "I'll order it tomorrow", "order it kal", "baad mein order it", "should i order it", "wait before you place it",
    "no, I am not ordering", "nothing for now", "thanks, maybe tomorrow", "I ate already", "abhi nahi",
])
def test_turning_it_down_leaves_nothing_for_a_later_yes(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 2)
    total = client.get("/api/cart")["total"]
    model.script = [says(f"Okay. The cart total is ₹{total}.")]
    assert not client.chat(message, chat)["done"]["awaiting_confirmation"]
    model.script = [says("Sure.")]
    assert not client.chat("yes", chat)["order"] and not orders(client)


@pytest.mark.parametrize("message", [
    "don't get rid of the masala dosa", "please do not decrease the masala dosa", "don't make it one",
    "masala dosa nikalna mat", "masala dosa cancel mat karo", "masala dosa remove bilkul mat karna",
    "Can you show me something cheaper?", "Can I get a less spicy one?", "Can you get it in fewer than 30 minutes?",
    "Can you order the same thing but cheaper next week?",
])
def test_these_never_take_the_line_out(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item, 2)
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": 0}), says("")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 2}


@pytest.mark.parametrize("message", ["show me one other option instead", "list two sweet dishes instead"])
def test_looking_for_something_else_is_still_looking(server, message):
    assert nlu.only_looking(message)


@pytest.mark.parametrize("message", ["remove the 400 limit, no limit now", "lift the ₹400 limit"])
def test_lifting_a_limit_by_its_figure_really_lifts_it(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat("Never more than ₹400 for any order.", chat)
    put(client, item, 1)
    assert "limit" in client.chat("make it two", chat)["text"] and cart(client) == {"Masala Dosa": 1}
    model.script = [says("Done.")]
    client.chat(message, chat)
    client.chat("make it two", chat)
    assert cart(client) == {"Masala Dosa": 2}


# ---- lowering a quantity in the user's own words --------------------------------------------------------------
def _lowering(make_user, model, message, to):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    put(client, one, 3)
    put(client, two, 3)
    model.script = [does("update_cart_item", {"dish_id": one["id"], "quantity": to}), says("")]
    client.chat(message, uuid.uuid4().hex)
    return cart(client)


@pytest.mark.parametrize("message, to", [
    ("Actually one masala dosa will do.", 1), ("Never mind that. Keep it to two and show the bill.", 2),
    ("Two masala dosa in total, and show the bill.", 2), ("Pehle wale ko wapas ek kar do.", 1),
    ("I reckon a pair is too much, one is fine for me", 1), ("can we settle on two", 2),
])
def test_a_stated_lower_number_is_carried_out(make_user, model, message, to):
    assert _lowering(make_user, model, message, to)["Masala Dosa"] == to


@pytest.mark.parametrize("message, to", [
    ("is one masala dosa enough?", 1), ("my friend said keep one", 1), ("maybe one, I am not sure", 1),
    ("if I say one later, ignore me", 1), ("I like that one", 1), ("give me one sec", 1), ("don't make it one", 1),
    ("we had one yesterday, it was great", 1), ("one more please", 1), ("one idli sambar will do", 1),
    ("deliver to flat two", 2),
])
def test_a_number_that_is_not_an_order_to_lower_changes_nothing(make_user, model, message, to):
    assert _lowering(make_user, model, message, to)["Masala Dosa"] == 3


@pytest.mark.parametrize("message", [
    "order kar do", "haan kar do", "confirm kar do", "yes do it", "please do", "do you deliver here", "do minute ruko",
    "one is not enough", "one isn't enough for us", "not one, keep them all", "make it one or two", "one or two, not sure",
    "my address is house 1, sector 2", "we are a family of two", "table for two", "split it two ways", "deliver by one",
    "i give them one star", "he wants one", "spice level two", "ek baar cart dikhao", "ek dum sahi hai",
    "one coke as well", "and one water bottle", "two spoons please", "apply one coupon", "show me one dessert",
    "just apply one coupon", "bring one water bottle", "keep two spoons ready", "set the delivery for two o'clock",
    "make it spice level 1", "sirf ek baat batao", "bas ek baar cart dikhao", "sirf ghar number 2 pe aana", "i only have one card",
    "you only added two", "sirf ek kyu dikha raha hai", "one masala dosa is missing from my last order",
    "my friend wants one masala dosa", "masala dosa 1 rating", "pack one dosa separately", "the masala one is spicy, keep it",
    "i do like dosa", "gate number two is fine", "cash on one is fine", "give us two plates and spoons",
    "my house number, two", "floor, 2", "rate the order, one",
])
def test_a_number_about_something_else_lowers_nothing(make_user, model, message):
    for to in (1, 2):
        assert _lowering(make_user, model, message, to)["Masala Dosa"] == 3


@pytest.mark.parametrize("message, to", [
    ("sirf ek dosa", 1), ("सिर्फ दो डोसा", 2), ("dosa do hi rakho", 2), ("one dosa is enough", 1),
    ("dosa bas do plate", 2), ("dosa, two then", 2), ("reduce the dosa to 2", 2),
    ("Hmm, the masala dosa is too much. Back to one.", 1),
])
def test_more_ways_of_stating_the_lower_number(make_user, model, message, to):
    assert _lowering(make_user, model, message, to)["Masala Dosa"] == to


# ---- "order it" with no preview waiting -----------------------------------------------------------------------
@pytest.mark.parametrize("message", ["Show me the final bill.", "Ab total dikhao, order mat karna abhi.", "What does the whole lot cost?"])
def test_a_refused_preview_attempt_does_not_block_showing_the_order(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 2)
    model.script = [does("view_cart", {}), does("preview_order", {}), says("I could not make a preview.")]
    turn = client.chat(message, chat)
    assert turn["done"]["awaiting_confirmation"] and not orders(client) and "could not make" not in turn["text"]
    assert client.chat("Perfect, order it.", chat)["order"]


@pytest.mark.parametrize("message", ["Chalo, kar do order.", "theek hai, order kar do", "Perfect, order it."])
def test_asking_to_place_it_gets_a_preview_the_next_yes_can_answer(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 1)
    model.script = [does("preview_order", {}), says("")]
    turn = client.chat(message, chat)
    assert turn["done"]["awaiting_confirmation"] and not turn["order"] and not orders(client)
    assert client.chat("yes", chat)["order"]


@pytest.mark.parametrize("message", ["what is the bill of rights?", "don't order it", "order mat karo", "I'll order it tomorrow",
                                     "should I order it"])
def test_a_preview_the_user_did_not_ask_for_is_still_refused(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 1)
    model.script = [does("preview_order", {}), says("Okay.")]
    assert not client.chat(message, chat)["done"]["awaiting_confirmation"]
    model.script = [says("Sure.")]
    assert not client.chat("yes", chat)["order"] and not orders(client)


@pytest.mark.parametrize("message", [
    "cancel it", "empty it", "cancel karna hai", "rehne do", "ruko", "रहने दो", "रुको", "wait", "hold on", "leave it", "skip it",
    "chhodo yaar", "thanks!", "धन्यवाद", "what's the weather?", "is it spicy?", "does it have peanuts?", "can I pay by cash?",
    "yes go ahead and tell me the weather", "yes go ahead, show me the menu", "yes, confirm my address first",
    "ok yes place a table booking", "haan confirm karo ki restaurant khula hai",
])
def test_looking_at_the_cart_does_not_put_up_an_order_nobody_asked_about(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 1)
    model.script = [does("view_cart", {}), does("preview_order", {}), says("Okay.")]
    assert not client.chat(message, chat)["done"]["awaiting_confirmation"]
    model.script = [says("Sure.")]
    assert not client.chat("yes", chat)["order"] and not orders(client)


@pytest.mark.parametrize("message", ["पूरा बिल दिखाइए, अभी ऑर्डर मत कीजिए।", "अब टोटल बता दीजिए।", "बिल दिखाइए।"])
def test_a_hindi_request_for_the_bill_shows_the_order(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 2)
    model.script = [does("view_cart", {}), says("कार्ट देख लिया।")]
    assert client.chat(message, chat)["done"]["awaiting_confirmation"] and not orders(client)


@pytest.mark.parametrize("message", ["Chalo, kar do order.", "ठीक है, अब ऑर्डर कर दीजिए।", "हाँ, ऑर्डर कर दो"])
def test_more_ways_of_saying_yes_to_the_shown_order(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    waiting(client, model, item, 1, chat)
    assert client.chat(message, chat)["order"] and len(orders(client)) == 1


@pytest.mark.parametrize("message", ["chalo, order mat karo", "ठीक है, ऑर्डर मत कीजिए", "chalo", "ठीक है", "हाँ पर अभी ऑर्डर मत करो",
                                     "chalo kar do order kya?", "ऑर्डर कब आएगा", "इसे रद्द कर दीजिए"])
def test_these_are_still_not_a_yes(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    waiting(client, model, item, 1, chat)
    model.script = [says("ठीक।")]
    assert not client.chat(message, chat)["order"] and not orders(client)


@pytest.mark.parametrize("message", ["बिल्कुल नहीं", "बिल्कुल नहीं, रहने दो"])
def test_absolutely_not_is_not_asking_for_the_bill(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 1)
    model.script = [does("view_cart", {}), says("ठीक।")]
    assert not client.chat(message, chat)["done"]["awaiting_confirmation"]


# ---- "make it two, show the total again" ----------------------------------------------------------------------
@pytest.mark.parametrize("message", ["Do plate kar do, phir se total dikhao, 900 ke andar hi.", "do plate kar do",
                                     "do plate kar do, total dikhao", "teen nahi, do plate kar do aur bill dikhao"])
def test_raising_to_two_plates_and_asking_for_the_total(make_user, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item, 1)
    turn = client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 2} and turn["done"]["awaiting_confirmation"] and not orders(client)


@pytest.mark.parametrize("message", ["do plate kar do?", "do plate mat karo, total dikhao", "do plate ka total kitna hoga",
                                     "do plate kar do mat, bas total dikhao", "agar do plate kar do to total kya hoga"])
def test_asking_what_two_would_cost_changes_nothing(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item, 1)
    model.script = [says("Around ₹550.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 1}


def test_two_plates_past_a_stated_ceiling_changes_nothing(make_user, model):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 1)
    ceiling = client.get("/api/cart")["total"] + 10
    turn = client.chat(f"Do plate kar do, total dikhao, {ceiling} ke andar hi.", chat)
    assert cart(client) == {"Masala Dosa": 1} and "limit" in turn["text"]


@pytest.mark.parametrize("message", ["do plate kar do to kitna lagega, batao", "do plate kar do baad me, abhi total dikhao",
                                     "dost ne kaha ki do plate kar do, total dikhao", "agar do plate kar do, total dikhao"])
def test_a_price_question_or_a_later_change_raises_nothing(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    put(client, item, 1)
    model.script = [says("Around ₹550.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {"Masala Dosa": 1}


def test_changing_two_lines_at_once_respects_the_stated_limit(make_user, model):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, one)
    put(client, two)
    ceiling = client.get("/api/cart")["total"] + 10
    turn = client.chat(f"masala dosa do kar do aur idli sambar do kar do, {ceiling} ke andar", chat)
    assert cart(client) == {"Masala Dosa": 1, "Idli Sambar": 1} and "limit" in turn["text"]


# ---- "looks right, go ahead and order" ------------------------------------------------------------------------
@pytest.mark.parametrize("message", ["Looks right. Go ahead and order.", "Yes, order those two.", "Yes, that one. Order it.",
                                     "Ab sahi hai, order kar do.", "Theek hai, ab confirm, order kar do."])
def test_these_place_the_order_on_screen(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    waiting(client, model, item, 2, chat)
    assert client.chat(message, chat)["order"] and len(orders(client)) == 1 and orders(client)[0]["items"][0]["quantity"] == 2


@pytest.mark.parametrize("message", [
    "Looks right.", "Looks right, but don't order.", "Yes, order those three.", "order it tomorrow", "Go ahead and order a coke.",
    "Ab sahi hai, order mat karo.", "theek hai, order kar do kya", "Yes, that one. Order it?", "ok confirm my address",
    "looks right, he said order it", "Yes. If it is under 200, order it.", "perfect, maybe confirm", "No. Order it.",
    "sahi hai, order kar do baad mein", "great, order it and add a coke",
])
def test_these_place_nothing(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    waiting(client, model, item, 2, chat)
    model.script = [says("Okay.")]
    assert not client.chat(message, chat)["order"] and not orders(client)


def test_after_the_preview_was_withdrawn_asking_to_order_shows_it_again(make_user, model):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 2)
    model.script = [says("I could not get the preview.")]
    turn = client.chat("Looks right. Go ahead and order.", chat)
    assert turn["done"]["awaiting_confirmation"] and not turn["order"] and not orders(client)


@pytest.mark.parametrize("message", ["Order that one.", "That one. Order it.", "That's the one, order it."])
def test_naming_one_of_two_dishes_places_nothing(make_user, model, message):
    one, two = two_at_one_restaurant("Masala Dosa", "Idli Sambar")
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, one)
    waiting(client, model, two, 1, chat)
    model.script = [says("Okay.")]
    assert not client.chat(message, chat)["order"] and not orders(client)


@pytest.mark.parametrize("message", [
    "Wait. Order it.", "Cancel. Confirm.", "Rehne do. Order kar do.", "After payday. Order it.", "Once mom agrees, place it",
    "Parso, order karo.", "अगर सस्ता हो, ऑर्डर कर दो", "कल, ऑर्डर कर दो", "He was like, order it", "I can't. Order it.",
])
def test_an_instruction_hedged_elsewhere_leaves_nothing_to_confirm(make_user, model, message):
    item = named("Masala Dosa", 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    put(client, item, 2)
    model.script = [says("Okay.")]
    turn = client.chat(message, chat)
    assert not turn["order"] and not turn["done"]["awaiting_confirmation"]
    model.script = [says("Sure.")]
    assert not client.chat("yes", chat)["order"] and not orders(client)
