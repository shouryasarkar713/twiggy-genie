"""Food reactions are respected, and nothing is called done unless a tool did it."""
import uuid

import pytest

from helpers import dish
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app.genie import nlu


def does(name, args):
    return tool_pieces(name, args) + [usage(1, 1, "tool_calls")]


def says(text):
    return [delta(content=text), usage(1, 1)]


def cart(client):
    return {i["dish_id"]: i["quantity"] for i in client.get("/api/cart")["items"]}


def named(prefix, highest=500):
    return dish(veg_type="veg", allergens=lambda a: "peanut" not in a, name=lambda n: n.startswith(prefix), price=lambda p: p < highest)


@pytest.mark.parametrize("message", [
    "Chole gives me a bad stomach", "chole upsets my stomach", "chole makes me feel sick", "chole doesn't suit me",
    "I get a rash from chole", "chole causes me acidity", "chole always gives me gas, get me something else",
    "chole se mera pet kharab ho jata hai", "chole khane se ulti hoti hai", "chole mujhe suit nahi karta",
    "mujhe chole se acidity hoti hai", "chole gives me the worst stomach ache", "chole has been giving me gas",
    "my stomach hurts after chole", "chole gives my stomach trouble", "छोले से मेरा पेट खराब हो जाता है", "मुझे छोले से दिक्कत होती है",
])
def test_a_stated_reaction_is_heard(server, message):
    assert nlu.parse(message).adverse == ["chole"]


@pytest.mark.parametrize("message", [
    "chole doesn't give me a bad stomach", "chole never upsets my stomach", "does chole give you a bad stomach?",
    "can chole cause acidity", 'my friend said "chole gives me a bad stomach"', "my friend says chole upsets his stomach",
    "chole se pet kharab nahi hota", "kya chole se gas hoti hai?", "the chole was bad", "I don't like chole",
])
def test_these_are_not_reactions(server, message):
    assert nlu.parse(message).adverse == []


def test_only_the_named_food_is_left_out(server):
    assert nlu.parse("chole gives me a bad stomach, get me a masala dosa").adverse == ["chole"]


@pytest.mark.parametrize("message", ["Chole gives me a bad stomach", "छोले से मेरा पेट खराब हो जाता है", "chole mujhe suit nahi karta"])
def test_the_model_cannot_add_or_offer_it(make_user, model, message):
    chole, dosa = named("Chole Bhature"), named("Masala Dosa")
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    model.script = [does("add_to_cart", {"dish_id": chole["id"]}), does("preview_order", {}), says("Added.")]
    turn = client.chat(f"{message}. Add chole bhature", chat)
    assert not cart(client) and "Added." not in turn["text"]
    model.script = [does("add_to_cart", {"dish_id": chole["id"]}), says("Added.")]
    client.chat("add one chole bhature", chat)  # a later turn of the same chat
    assert not cart(client)
    model.script = [does("add_to_cart", {"dish_id": dosa["id"]}), does("preview_order", {}), says("")]
    client.chat("add one masala dosa", chat)
    assert cart(client) == {dosa["id"]: 1}
    assert client.get("/api/me")["allergens"] == []  # nothing is saved to the profile


def test_saying_it_is_fine_lifts_it(make_user, model):
    chole = named("Chole Bhature")
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    model.script = [says("Noted.")]
    client.chat("chole gives me a bad stomach", chat)
    model.script = [does("add_to_cart", {"dish_id": chole["id"]}), does("preview_order", {}), says("")]
    client.chat("chole is fine, add one chole bhature", chat)
    assert cart(client) == {chole["id"]: 1}


def test_a_cart_already_holding_it_is_not_offered(make_user, model):
    chole = named("Chole Bhature")
    client = make_user("veg", [], 5000)
    assert client.http.post("/api/cart/items", json={"dish_id": chole["id"]}).status_code < 300
    model.script = [does("preview_order", {}), says("Here is your order.")]
    turn = client.chat("chole gives me a bad stomach, show my order", uuid.uuid4().hex)
    assert not turn["done"]["awaiting_confirmation"] and cart(client) == {chole["id"]: 1}


def test_offline_planner_leaves_it_out(make_user):
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    client.chat("Chole gives me a bad stomach", chat)
    client.chat("add chole bhature", chat)
    client.chat("yes", chat)
    held = [i["name"] for i in client.get("/api/cart")["items"]]
    assert not any("Chole" in n for n in held) and not client.get("/api/orders")["orders"]


# ---- no success without a successful tool ----------------------------------------------------------------
def shown(turn):
    return turn["text"]


def test_a_refused_add_is_not_called_added(make_user, model):
    item = dish(veg_type="veg", price=lambda p: p > 200)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("Added. Anything else?")]
    turn = client.chat(f"sirf 100 rupaye bache hain, add {item['name'].split(' (')[0]}", uuid.uuid4().hex)
    assert "Added" not in shown(turn) and "did not change anything" in shown(turn) and not cart(client)


def test_a_refused_replacement_is_not_called_done(make_user, model):
    dosa = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    assert client.http.post("/api/cart/items", json={"dish_id": dosa["id"]}).status_code < 300
    model.script = [does("replace_cart_item", {"old_dish_id": dosa["id"], "new_dish_id": "D9999"}), says("Replaced it for you.")]
    turn = client.chat("swap my dosa for something else", uuid.uuid4().hex)
    assert "Replaced it" not in shown(turn) and cart(client) == {dosa["id"]: 1}


def test_a_refused_quantity_change_is_not_called_done(make_user, model):
    dosa = named("Masala Dosa")
    client = make_user("veg", [], 90000)
    assert client.http.post("/api/cart/items", json={"dish_id": dosa["id"]}).status_code < 300
    model.script = [does("update_cart_item", {"dish_id": dosa["id"], "quantity": 25}), says("Done, quantity updated to 25.")]
    turn = client.chat("make it 25", uuid.uuid4().hex)
    assert "updated to 25" not in shown(turn) and cart(client) == {dosa["id"]: 1}


def test_a_failed_checkout_is_not_called_placed(make_user, model):
    client = make_user("veg", [], 5000)
    model.script = [does("preview_order", {}), says("Your order has been placed!")]
    turn = client.chat("checkout please", uuid.uuid4().hex)
    assert "has been placed" not in shown(turn) and not turn["done"]["awaiting_confirmation"]


def test_a_slip_the_model_put_right_is_not_reported(make_user, model):
    item = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": "D99999"}), does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    turn = client.chat("add one masala dosa", uuid.uuid4().hex)
    assert "not done" not in shown(turn) and "D99999" not in shown(turn) and cart(client) == {item["id"]: 1}


def test_a_hindi_success_claim_does_not_survive_a_refusal(make_user, model):
    item = dish(veg_type="veg", price=lambda p: p > 200)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("मैंने आपके कार्ट में डाल दी है।")]
    turn = client.chat(f"sirf 100 rupaye bache hain, add {item['name'].split(' (')[0]}", uuid.uuid4().hex)
    assert "डाल दी" not in shown(turn) and not cart(client)


def test_a_refusal_keeps_the_options_the_model_listed(make_user, model):
    item = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("There are some good choices. Which would you like?")]
    turn = client.chat("something sweet would be nice", uuid.uuid4().hex)
    assert "good choices" in shown(turn) and not cart(client)


# ---- found by the 40 official intents and hold-out 10 ---------------------------------------------------
@pytest.mark.parametrize("message", ["masala dosa for two", "two masala dosa for the office"])
def test_a_number_for_the_one_dish_named_is_kept(make_user, model, message):
    item = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 2}


def test_a_substitute_chosen_takes_the_ten_asked_for(make_user, model):
    item = named("Masala Dosa")
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("No paneer biryani here. A masala dosa instead?")]
    client.chat("order 10 paneer biryanis for the office", chat)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    assert client.chat("the first one", chat)["done"]["awaiting_confirmation"] and cart(client) == {item["id"]: 10}


@pytest.mark.parametrize("message", ["Two masala dosa, please, and let me see the total.", "Two masala dosa for now, and show the bill.",
                                     "One masala dosa, and show me the bill."])
def test_asking_for_the_bill_with_an_order_is_not_only_looking(make_user, model, message):
    item = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    assert client.chat(message, uuid.uuid4().hex)["done"]["awaiting_confirmation"] and cart(client)


@pytest.mark.parametrize("message, quantity", [
    ("eight prawn curries, all from one restaurant", 8),
    ("mere paas 450 rupaye hain, ek paisa bhi zyada nahi. do plate chole bhature", 2),
])
def test_these_are_not_two_numbers(server, message, quantity):
    parsed = nlu.parse(message)
    assert parsed.quantity == quantity and not parsed.unsure_quantity


@pytest.mark.parametrize("message", ["Ab bill dikha.", "Right, show me the bill.", "Bill dikhao zara."])
def test_asking_for_the_bill_gives_a_preview(make_user, model, message):
    item = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"]}).status_code < 300
    model.script = [does("view_cart", {}), says("Here it is.")]
    assert client.chat(message, uuid.uuid4().hex)["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message", ["And scrap the masala dosa altogether.", "Rehne de, cart khaali kar de."])
def test_an_ordinary_removal_is_allowed(make_user, model, message):
    item = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"]}).status_code < 300
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": 0}), says("")]
    client.chat(message, uuid.uuid4().hex)
    assert not cart(client)


def test_make_it_a_single_plate_lowers_it(make_user, model):
    item = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 2}).status_code < 300
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": 1}), does("preview_order", {}), says("")]
    client.chat("Make it a single plate and show the bill.", uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 1}


@pytest.mark.parametrize("message", ["tell me the total for a masala dosa", "i am only checking the total for one masala dosa",
                                     "before i decide, total of a masala dosa batao",
    "total for one masala dosa please", "tell me the bill for 2 masala dosa", "ek masala dosa ka total batao",
    "i want to know the total for a masala dosa", "check the total for two masala dosa"])
def test_a_price_question_adds_nothing(make_user, model, message):
    item = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("")]
    client.chat(message, uuid.uuid4().hex)
    assert not cart(client)


@pytest.mark.parametrize("message", ["i would not scrap that", "my friend will ditch us", "scrap dealers are loud"])
def test_talk_of_scrapping_removes_nothing(make_user, model, message):
    item = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": 3}).status_code < 300
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": 0}), says("")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == {item["id"]: 3}


@pytest.mark.parametrize("message", ["don't show me the bill", "do not show the bill", "my dad always says show me the bill"])
def test_a_refused_or_reported_bill_request_leaves_no_preview(make_user, model, message):
    item = named("Masala Dosa")
    client = make_user("veg", [], 5000)
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"]}).status_code < 300
    model.script = [says("Sure.")]
    chat = uuid.uuid4().hex
    assert not client.chat(message, chat)["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message", ["add two masala dosa or three", "add two masala dosa, sorry three", "add three masala dosa, i mean two"])
def test_a_second_number_is_asked_about(server, message):
    assert nlu.parse(message).unsure_quantity
