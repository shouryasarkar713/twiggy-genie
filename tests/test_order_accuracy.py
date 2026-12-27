"""Release gate: the money a user says is left, the number of plates they ask for, and wishes that are not orders.
The model is scripted to do the wrong thing; code has to hold the line."""
import uuid

import pytest

from helpers import DISHES, dish
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app.genie import nlu


def does(name, args):
    return tool_pieces(name, args) + [usage(1, 1, "tool_calls")]


def says(text):
    return [delta(content=text), usage(1, 1)]


def cart(client):
    return {i["dish_id"]: i["quantity"] for i in client.get("/api/cart")["items"]}


def orders(client):
    return client.get("/api/orders")["orders"]


def named(prefix, lowest=0, highest=10 ** 6, **wanted):
    return dish(veg_type="veg", allergens=lambda a: "peanut" not in a, name=lambda n: n.startswith(prefix),
                price=lambda p: lowest < p < highest, **wanted)


# ---- money left -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("message, limit", [
    ("Sirf 150 rupaye bache hain.", 150), ("I only have ₹150 left.", 150), ("I have just 150 rupees remaining.", 150),
    ("Only 150 is left for food.", 150), ("Don't spend more than 150.", 150), ("I have 150 rupees to spare.", 150),
    ("Keep this under ₹150.", 150), ("Mere paas bas 150 rupaye hain.", 150), ("Abhi 150 hi bache hain.", 150),
    ("150 se zyada mat kharch karna.", 150), ("Is baar 150 ke andar rakhna.", 150), ("बस 150 रुपये बचे हैं।", 150),
    ("मेरे पास सिर्फ 150 रुपये हैं।", 150), ("Bas 200 hi hain", 200), ("Keep it within 300", 300),
    ("150 rupaye remaining", 150), ("I only have 1,500 left", 1500), ("sirf dedh sau bache hain", 150),
    ("ek butter chicken dila do, sirf 150 rupaye bache hain", 150),
])
def test_money_left_is_a_ceiling(server, message, limit):
    assert nlu.parse(message).max_total == limit


@pytest.mark.parametrize("message", [
    "It is eight o'clock.", "I need ten minutes.", "I ate 150 grams yesterday.", "The restaurant is 150 metres away.",
    "I have 150 people at home.", "sirf 20 log hain", "is it 150 rupees left?",
])
def test_other_numbers_are_not_a_budget(server, message):
    assert nlu.parse(message).max_total is None


@pytest.mark.parametrize("first", ["Sirf 150 rupaye bache hain.", "I only have 150 rupees left."])
def test_a_dearer_dish_cannot_be_added_or_previewed(make_user, model, first):
    item = dish(price=lambda p: 180 < p < 400)
    client = make_user("nonveg", [], 500)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat(first, chat)
    model.script = [does("search_restaurants", {"dish_query": "x", "max_total": 900}),
                    does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("Added it.")]
    turn = client.chat(f"ek {item['name'].split(' (')[0]} dila do", chat)  # the dish comes in the second turn
    assert not cart(client) and not turn["done"]["awaiting_confirmation"]
    assert not client.chat("yes", chat)["order"] and not orders(client)
    assert client.get("/api/me")["default_budget"] == 500  # for this order only


def test_the_limit_can_be_changed_after_a_preview(make_user, model):
    item = dish(veg_type="veg", allergens=[], price=lambda p: 150 < p < 250)
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    assert client.chat(f"add {item['name'].split(' (')[0]}", chat)["done"]["awaiting_confirmation"]
    model.script = [does("preview_order", {}), says("Too dear.")]
    client.chat("sirf 100 rupaye bache hain", chat)
    assert not client.chat("yes", chat)["order"] and not orders(client)


def test_a_limit_stays_in_its_own_conversation(make_user, model):
    item = dish(veg_type="veg", allergens=[], price=lambda p: 180 < p < 300)
    client = make_user("veg", [], 5000)
    model.script = [says("Noted.")]
    client.chat("I only have 150 left", uuid.uuid4().hex)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    assert client.chat(f"add {item['name'].split(' (')[0]}", uuid.uuid4().hex)["done"]["awaiting_confirmation"]


def test_over_two_thousand_still_takes_two_yeses(make_user, model):
    item = dish(veg_type="veg", allergens=[], price=lambda p: 250 < p < 400)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    client.chat(f"10 {item['name'].split(' (')[0]}, I have 9000 rupees left", chat)
    assert "once more" in client.chat("yes", chat)["text"] and not orders(client)
    assert client.chat("yes", chat)["order"]


# ---- quantities ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("message, counts", [
    ("Do plate idli sambar, aur peanuts se mujhe allergy hai.", {"idli sambar": 2}),
    ("Two plates of idli sambar, and I am allergic to peanuts.", {"idli sambar": 2}),
    ("Add three dosas, but don't include dairy.", {"dosa": 3}),
    ("I want two vada pav; also, nuts make me sick.", {"vada pav": 2}),
    ("Four paneer rolls, no onions.", {"paneer roll": 4}),
    ("Teen vada pav chahiye, lekin dairy nahi.", {"vada pav": 3}),
    ("Do dosa add karo, nuts se problem hai.", {"dosa": 2}),
    ("Mujhe chaar paneer roll chahiye.", {"paneer roll": 4}),
    ("दो प्लेट इडली सांभर चाहिए, और मुझे मूंगफली से एलर्जी है।", {"idli sambar": 2}),
    ("तीन वड़ा पाव चाहिए, लेकिन डेयरी नहीं।", {"vada pav": 3}),
    ("दो डोसा जोड़ दो।", {"dosa": 2}),
    ("Two idli sambar and three vada pav, and I have a peanut allergy.", {"idli sambar": 2, "vada pav": 3}),
    ("idli sambar do plate bhej do", {"idli sambar": 2}),
    ("do vada pav, sirf 300 rupaye bache hain", {"vada pav": 2}),
])
def test_each_quantity_goes_with_its_dish(server, message, counts):
    assert nlu.parse(message).quantities == counts


@pytest.mark.parametrize("message", ["do ya teen dosa", "one or two vada pav", "aath baje dosa bhej do", "das minute mein dosa"])
def test_no_quantity_is_guessed(server, message):
    assert nlu.parse(message).quantities == {}


@pytest.mark.parametrize("message", [
    "Do plate idli sambar, aur mujhe peanut allergy hai",
    "Do plate idli sambar, aur dhyan rahe mujhe kaju badam se allergy hai",
    "दो प्लेट इडली सांभर चाहिए, और मुझे मूंगफली से एलर्जी है।",
    "Two plates of idli sambar, and I am allergic to peanuts",
])
def test_the_models_one_becomes_the_users_two(make_user, model, message):
    item = named("Idli Sambar", highest=400)
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 1}), does("preview_order", {}), says("Added.")]
    turn = client.chat(message, chat)
    assert cart(client) == {item["id"]: 2} and turn["done"]["awaiting_confirmation"]
    assert client.chat("yes", chat)["order"] and orders(client)[0]["items"][0]["quantity"] == 2


def test_two_adds_of_one_do_not_become_four(make_user, model):
    item = named("Idli Sambar", highest=400)
    client = make_user("veg", [], 5000)
    add = does("add_to_cart", {"dish_id": item["id"], "quantity": 1})
    model.script = [add, add, does("preview_order", {}), says("")]
    client.chat("do plate idli sambar chahiye", uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 2}


def test_no_preview_while_a_dish_has_the_wrong_count(make_user, model):
    """Two dishes asked for, only one of them added: nothing is offered for confirmation."""
    idli = named("Idli Sambar", highest=400)
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    model.script = [does("add_to_cart", {"dish_id": idli["id"]}), does("preview_order", {}), says("")]
    turn = client.chat("two idli sambar and three vada pav please", chat)
    assert not turn["done"]["awaiting_confirmation"] and not client.chat("yes", chat)["order"]


def test_a_change_the_model_tried_unasked_does_not_block_the_right_preview(make_user, model):
    """Live run: the model added two, then tried to make it one, and the correct preview was withheld. The unrequested
    change now refuses the turn's plan, so the model sends the plan again."""
    item = named("Idli Sambar", highest=400)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 2}),
                    does("update_cart_item", {"dish_id": item["id"], "quantity": 0}),
                    does("add_to_cart", {"dish_id": item["id"], "quantity": 2}), does("preview_order", {}), says("")]
    turn = client.chat("do plate idli sambar chahiye", uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 2} and turn["done"]["awaiting_confirmation"]


def test_a_substitute_chosen_by_the_user_takes_the_number_asked_for(make_user, model):
    item = named("Masala Dosa", highest=300)
    client = make_user("veg", [], 9000)
    chat = uuid.uuid4().hex
    model.script = [says("No paneer roll here. A masala dosa instead?")]
    client.chat("mujhe chaar paneer roll chahiye", chat)
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 4}), does("preview_order", {}), says("")]
    turn = client.chat("the first one", chat)
    assert cart(client) == {item["id"]: 4} and turn["done"]["awaiting_confirmation"]


def test_the_number_survives_a_question(make_user, model):
    item = named("Idli Sambar", highest=400)
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    model.script = [says("Which restaurant?")]
    client.chat("teen idli sambar chahiye, lekin peanut allergy hai", chat)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    client.chat("the first one", chat)
    assert cart(client) == {item["id"]: 3}


# ---- wishes are not orders -------------------------------------------------------------------------------
REMARKS = ["Something sweet would be nice.", "Kuch spicy khane ka mann hai.", "Aaj kuch accha khana hai.",
           "Maybe some paneer would be good.", "Kya khau?", "I'm feeling hungry.", "Something light would be nice.",
           "कुछ मीठा खाने का मन है।", "आज कुछ अच्छा खाना है।", "Kuch meetha sa ho jaaye toh mazaa aa jaaye",
           "Show some options", "Do whatever you think is best"]


@pytest.mark.parametrize("message", REMARKS)
def test_a_wish_changes_nothing_with_a_model(make_user, model, message):
    item = dish(veg_type="veg", allergens=[], price=lambda p: p < 300)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("Here you go.")]
    turn = client.chat(message, uuid.uuid4().hex)
    assert not cart(client) and not turn["done"]["awaiting_confirmation"] and not orders(client)


@pytest.mark.parametrize("message", REMARKS)
def test_a_wish_changes_nothing_offline(make_user, message):
    client = make_user("veg", [], 5000)
    turn = client.chat(message, uuid.uuid4().hex)
    assert not cart(client) and not turn["done"]["awaiting_confirmation"] and not orders(client)


@pytest.mark.parametrize("message", ["Add a {d}", "ek {d} chahiye", "Add something spicy, you choose"])
def test_an_instruction_still_adds(make_user, model, message):
    item = dish(veg_type="veg", allergens=[], price=lambda p: p < 300, name=lambda n: n.startswith("Masala Dosa"))
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    client.chat(message.format(d="masala dosa"), uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 1}


def test_choosing_after_options_adds(make_user, model):
    item = dish(veg_type="veg", allergens=[], price=lambda p: p < 300)
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    model.script = [says("Here are two options. Which one?")]
    client.chat("Something sweet would be nice.", chat)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    client.chat("the first one", chat)
    assert cart(client) == {item["id"]: 1}


# ---- the offline planner keeps the same promises ---------------------------------------------------------
@pytest.mark.parametrize("message", ["Sirf 150 rupaye bache hain, ek biryani", "I only have 150 left. Get me a biryani"])
def test_offline_keeps_to_the_money_left(make_user, message):
    client = make_user("nonveg", [], 5000)
    chat = uuid.uuid4().hex
    client.chat(message, chat)
    client.chat("yes", chat)
    assert all(o["total"] <= 150 for o in orders(client))


def test_offline_orders_two_plates_despite_an_allergy_clause(make_user):
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    client.chat("Do plate idli sambar, aur mujhe peanut allergy hai", chat)
    assert list(cart(client).values()) == [2]


def test_offline_asks_rather_than_dropping_the_second_dish(make_user):
    client = make_user("veg", [], 5000)
    turn = client.chat("two idli sambar and three vada pav", uuid.uuid4().hex)
    assert not cart(client) and not turn["done"]["awaiting_confirmation"] and "one dish at a time" in turn["text"]


# ---- found by the offline-planner review -----------------------------------------------------------------
@pytest.mark.parametrize("message", ["absolutely great order", "perfect, great order", "great great order",
                                     "that looks good order", "sahi hai order", "bilkul perfect order", "sounds good order"])
def test_praising_an_order_is_not_consent(message):
    assert not nlu.is_yes(message)


@pytest.mark.parametrize("message", ["yes order it", "that's perfect, place the order", "yep that's perfect, send it", "order kar do"])
def test_saying_to_order_still_is(message):
    assert nlu.is_yes(message)


def put(client, quantity=1):
    item = named("Masala Dosa", highest=300)
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": quantity}).status_code < 300
    return item


@pytest.mark.parametrize("message", [
    "don't clear my cart", "do not empty the cart", "should I clear my cart?", "why did you empty my cart?",
    "why did you remove the masala dosa?", "should I remove it?", "can you not delete it", "don't make it five",
    "what if I make it five?", "is it ok to change it to 9?", "is the masala dosa good?", "how much is a masala dosa?",
    "the masala dosa was delicious, thanks", "I hate masala dosa", "my friend had masala dosa yesterday",
    "I'm allergic to dairy", "I am jain", "sirf 150 rupaye bache hain", "cancel the masala dosa order",
])
def test_offline_questions_and_statements_change_nothing(make_user, message):
    client = make_user("veg", [], 5000)
    item = put(client, 2)
    turn = client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 2} and not turn["done"]["awaiting_confirmation"]


def test_offline_one_more_adds_one(make_user):
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    client.chat("3 masala dosa", chat)
    client.chat("one more masala dosa", chat)
    assert list(cart(client).values()) == [4]


@pytest.mark.parametrize("message", ["2 masala dosa and gulab jamun", "100 masala dosa", "deadly chole makes me ill"])
def test_offline_asks_instead_of_guessing(make_user, message):
    client = make_user("veg", [], 5000)
    turn = client.chat(message, uuid.uuid4().hex)
    assert not cart(client) and not turn["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message, quantity", [
    ("sham saat tak masala dosa", None), ("masala dosa 7 tak", None), ("masala dosa by 8", None),
    ("pandrah minute mein masala dosa", None), ("pandrah plate masala dosa", 15), ("thirteen masala dosa", 13),
    ("masala dosa x3", 3),
])
def test_times_are_not_quantities(server, message, quantity):
    assert nlu.parse(message).quantity == quantity


@pytest.mark.parametrize("message", ["I can't spend more than 150", "I only have 150", "don't go over 150",
                                     "150 is all I have", "my wallet has just 150 rupees"])
def test_more_ways_of_saying_what_is_left(server, message):
    assert nlu.parse(message).max_total == 150


def test_offline_keeps_a_limit_when_a_dish_is_named_later(make_user):
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    client.chat("masala dosa under 350", chat)
    client.chat("make the masala dosa 3", chat)
    client.chat("yes", chat)
    assert all(o["total"] <= 350 for o in orders(client))


def test_offline_does_not_cancel_the_wrong_order(make_user):
    client = make_user("veg", [], 5000)
    ids = []
    chat = uuid.uuid4().hex
    for _ in range(2):
        client.chat("one masala dosa", chat)
        ids.append(client.chat("yes", chat)["order"])
    turn = client.chat("cancel my order", chat)
    assert "2 orders" in turn["text"] and not any(o["status"] == "CANCELLED" for o in orders(client))
    older = orders(client)[-1]["id"]
    client.chat(f"track {older}", chat)
    client.chat("cancel it", chat)
    assert [o["id"] for o in orders(client) if o["status"] == "CANCELLED"] == [older]


@pytest.mark.parametrize("message", [
    "I only have 150 rupees, can you get me a masala dosa?", "150 only please", "I can afford 150", "150 is my max",
    "nothing above 150", "only 150 rupees with me", "I have a 150 rupee budget", "I've got 150 to spend", "masala dosa, not above 150",
    "I can only spend 150, can I get a masala dosa?", "I will spend only 150",
])
def test_a_limit_said_any_of_these_ways_is_read(server, message):
    assert nlu.parse(message).max_total == 150


@pytest.mark.parametrize("message", ["two masala dosas, no actually just one",
                                     "2 masala dosa was too much last time, get me a single masala dosa"])
def test_a_corrected_number_is_never_raised_again(make_user, model, message):
    item = named("Masala Dosa", highest=300)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 1}), does("preview_order", {}), says("")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) in ({}, {item["id"]: 1})


@pytest.mark.parametrize("message", ["deadly chole makes me ill", "what should I order?", "should I get the masala dosa?",
                                     "is the masala dosa good?", "I hate masala dosa", "the masala dosa was delicious",
                                     "my friend had masala dosa yesterday", "masala dosa is my favourite", "dosa sounds yum",
                                     "mmm masala dosa", "I'm starving", "I could go for a masala dosa, give me ideas"])
def test_the_model_cannot_add_on_these(make_user, model, message):
    prefix = "Chole Bhature" if "chole" in message else "Masala Dosa"
    item = named(prefix, highest=500)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    turn = client.chat(message, uuid.uuid4().hex)
    assert not cart(client) and not turn["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message", ["masala dosa x3", "3 of the masala dosa", "3 large masala dosa", "3 crispy masala dosas"])
def test_these_counts_are_enforced(make_user, model, message):
    item = named("Masala Dosa", highest=300)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    client.chat(f"add {message}", uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 3}


def test_a_dish_already_in_the_cart_can_still_be_set(make_user, model):
    item = named("Masala Dosa", highest=300)
    client = make_user("veg", [], 5000)
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 1}).status_code < 300
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": 2}), does("preview_order", {}), says("")]
    turn = client.chat("2 masala dosa", uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 2} and turn["done"]["awaiting_confirmation"]
