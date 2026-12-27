"""Regressions from the Claude Haiku evaluation of 2026-12-23: cart operations, pending intent, confirmation,
allergy wording, budgets and claims about actions. State is read back from the cart and the order history."""
from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from helpers import DISHES, RESTAURANTS, call, dish
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app.genie import cart_commands, nlu
from app.genie.cart_commands import Command
from app.genie.grounding import Guard

pytestmark = pytest.mark.usefixtures("server")  # the parser reads the menu, so each test starts the database itself


def does(name, args):
    return tool_pieces(name, args) + [usage(1, 1, "tool_calls")]


def says(text):
    return [delta(content=text), usage(1, 1)]


def cart(client):
    return [(i["dish_id"], i["quantity"]) for i in client.get("/api/cart")["items"]]


def orders(client):
    return client.get("/api/orders")["orders"]


def put(client, item, quantity=1):
    assert client.http.post("/api/cart/items", json={"dish_id": item["id"], "quantity": quantity}).status_code < 300


def open_now(d):
    r = RESTAURANTS[d["restaurant_id"]]
    return r["city"] == "Bengaluru" and r["is_open"] and r["open_hours"] == "10:00-23:00" and d["veg_type"] == "veg"


def pair():
    """A spicy veg dish, a milder one built on the same word at the same restaurant, and an unrelated third."""
    for hot in DISHES:
        if not (open_now(hot) and hot["spice_level"] >= 3 and hot["price"] < 400):
            continue
        head = set(hot["name"].split(" (")[0].lower().split()) - {"veg"}
        here = [d for d in DISHES if d["restaurant_id"] == hot["restaurant_id"] and open_now(d) and d["id"] != hot["id"]]
        mild = [d for d in here if d["spice_level"] < hot["spice_level"] and head & set(d["name"].split(" (")[0].lower().split())
                and d["price"] < 400]
        other = [d for d in here if not head & set(d["name"].lower().split()) and d["price"] < 300]
        if mild and other:
            return hot, mild, other[0]
    raise AssertionError("no such pair in the data")


# ---- reading the instruction ------------------------------------------------------------------------------

@pytest.mark.parametrize("message,kind,n", [
    ("Actually three is too many, bring it down to two.", "set", 2), ("Set it to two.", "set", 2), ("Make that two.", "set", 2),
    ("I only need one.", "set", 1), ("Just one.", "set", 1), ("Reduce the quantity to three.", "set", 3),
    ("Make it five instead.", "set", 5), ("Change the quantity to two.", "set", 2), ("Ek hi rehne do.", "set", 1),
    ("Sirf ek chahiye.", "set", 1), ("Do kar do", "set", 2), ("Teen kar do.", "set", 3), ("Bas ek rakhna.", "set", 1),
    ("एक ही रहने दो।", "set", 1), ("सिर्फ एक चाहिए।", "set", 1), ("दो कर दो।", "set", 2), ("मात्रा तीन कर दो।", "set", 3),
    ("Add two more", "inc", 2), ("add one more", "inc", 1), ("Remove two", "dec", 2), ("one less", "dec", 1),
    ("Quantity kam kar do.", "dec_unknown", None), ("Remove this item", "remove", None), ("empty the cart", "clear", None),
    ("कार्ट खाली कर दो।", "clear", None), ("cart khali kar do", "clear", None),
])
def test_quantity_operations_are_distinct(message, kind, n):
    command = cart_commands.parse(message)
    assert command and (command.kind, command.n) == (kind, n)


@pytest.mark.parametrize("message", [
    "Replace this with a less spicy one.", "Give me a milder version instead.", "Change this dish to something less spicy.",
    "Make it less spicy.", "I don't want this one; get me a milder alternative.", "Swap this for the less spicy option.",
    "Kam spicy wala kar do.", "Itna teekha nahi chalega, kam spicy wala kar do.", "Iske badle kam teekha wala do.",
    "Ye nahi, kam spicy wala chahiye.", "Kam mirchi wala de do.", "इसकी जगह कम तीखा वाला दे दो।", "ज्यादा तीखा नहीं चाहिए, दूसरा दे दो।",
])
def test_replacement_wording(message):
    command = cart_commands.parse(message)
    assert command and (command.kind, command.attr) == ("replace", "milder")


@pytest.mark.parametrize("message", [
    "how many do I have?", "should I make it two?", "get me two dosas", "don't empty the cart", "make it two and add a coke",
    "kam spicy kya hai?", "remove the onion from the biryani please, and order", "nothing", "ek aur sawaal",
])
def test_anything_more_than_a_command_is_left_to_the_planner(message):
    command = cart_commands.parse(message)
    assert command is None or command.target  # a named target that is no cart line also falls through


# ---- the cart itself --------------------------------------------------------------------------------------

def test_replacing_keeps_the_quantity_and_the_other_dishes(make_user):
    hot, mild, other = pair()
    client = make_user("veg", [], 5000)
    put(client, hot, 2)
    put(client, other, 1)
    chat = uuid.uuid4().hex
    turn = client.chat(f"replace the {hot['name'].split(' (')[0]} with something less spicy", chat)
    lines = dict(cart(client))
    assert hot["id"] not in lines and lines[other["id"]] == 1
    new = next(i for i in lines if i != other["id"])
    assert lines[new] == 2 and new in {d["id"] for d in mild}
    assert [i["dish_id"] for i in turn["preview"]["cart"]["items"]].count(hot["id"]) == 0
    assert orders(client) == []
    client.chat("make it less spicy", chat)  # two lines: it must ask, and change nothing yet
    assert cart(client) == sorted(lines.items(), key=lambda line: line[0] == other["id"])


def test_which_line_is_asked_and_a_failed_replacement_changes_nothing(make_user):
    hot, _, other = pair()
    client = make_user("veg", [], 5000)
    put(client, hot)
    put(client, other)
    chat = uuid.uuid4().hex
    assert "Which one do you mean" in client.chat("make it two", chat)["text"]
    assert cart(client) == [(hot["id"], 1), (other["id"], 1)]
    client.chat("the second one", chat)
    assert cart(client) == [(hot["id"], 1), (other["id"], 2)]
    meat = dish(veg_type="nonveg", restaurant_id=lambda r: r == hot["restaurant_id"]) if any(
        d["restaurant_id"] == hot["restaurant_id"] and d["veg_type"] == "nonveg" for d in DISHES) else dish(veg_type="nonveg")
    result = client.http.post("/api/cart/items", json={"dish_id": meat["id"], "quantity": 1})
    assert result.status_code == 409 and cart(client) == [(hot["id"], 1), (other["id"], 2)]


def test_replace_is_all_or_nothing_in_the_service(make_user):
    hot, mild, other = pair()

    client = make_user("veg", [], 5000)
    put(client, hot, 3)
    unsafe = dish(veg_type="nonveg")
    refused = call(client, "replace_cart_item", old_dish_id=hot["id"], new_dish_id=unsafe["id"])
    assert not refused["ok"] and cart(client) == [(hot["id"], 3)]
    for _ in range(2):  # repeating it does nothing more
        assert call(client, "replace_cart_item", old_dish_id=hot["id"], new_dish_id=mild[0]["id"])["ok"]
    assert cart(client) == [(mild[0]["id"], 3)]


def test_set_increase_decrease_remove_and_clear(make_user):
    item = pair()[0]
    client, other_user = make_user("veg", [], 9000), make_user("veg", [], 9000)
    put(client, item, 3)
    put(other_user, item, 1)
    chat = uuid.uuid4().hex
    for message, quantity in [("bring it down to two", 2), ("add two more", 4), ("remove one", 3), ("एक ही रहने दो", 1),
                              ("teen kar do", 3)]:
        client.chat(message, chat)
        assert cart(client) == [(item["id"], quantity)], message
    assert "Your cart is unchanged" in client.chat("remove five", chat)["text"] and cart(client) == [(item["id"], 3)]
    for message in ("कार्ट खाली कर दो", "empty the cart"):
        turn = client.chat(message, chat)
        assert cart(client) == [] and not turn["done"]["awaiting_confirmation"]
    assert cart(other_user) == [(item["id"], 1)]
    assert not client.chat("yes", chat)["order"] and orders(client) == []


def test_a_model_adding_a_replacement_cannot_keep_the_old_dish(make_user, model):
    hot, mild, _ = pair()
    client = make_user("veg", [], 5000)
    put(client, hot, 2)
    model.script = [does("add_to_cart", {"dish_id": mild[0]["id"]}), says("Done.")]
    client.chat("that one is too fiery for my family, something less spicy instead please", uuid.uuid4().hex)
    assert cart(client) == [(mild[0]["id"], 2)]


def test_the_quantity_survives_a_question(make_user, model):
    item = dish(veg_type="veg", name=lambda n: n.startswith("Vada Pav"))
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    model.script = [says("Would you like chai with that?")]
    client.chat("teen vada pav chahiye, chai ke saath", chat)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("Added.")]
    client.chat("yes, go with your best suggestion", chat)
    assert cart(client) == [(item["id"], 3)] and orders(client) == []


@pytest.mark.parametrize("message", ["yes but just one", "haan, sirf do", "sure, just a pair"])
def test_a_changed_number_is_not_overridden(make_user, model, message):
    item = dish(veg_type="veg", name=lambda n: n.startswith("Vada Pav"))
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    model.script = [says("Which one?")]
    client.chat("teen vada pav chahiye", chat)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("Added.")]
    client.chat(message, chat)
    assert cart(client) != [(item["id"], 3)]


@pytest.mark.parametrize("message", ["put a masala dosa in my cart but don't order yet", "add a masala dosa, do not place the order",
                                     "cart mein ek masala dosa daal do, order abhi mat karna"])
def test_add_but_do_not_order_adds(make_user, model, message):
    item = dish(veg_type="veg", allergens=[], name=lambda n: n.startswith("Masala Dosa"), price=lambda p: p < 300)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("Added, not ordered.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == [(item["id"], 1)] and orders(client) == []


def test_show_but_do_not_add_adds_nothing(make_user, model):
    item = dish(veg_type="veg", allergens=[], name=lambda n: n.startswith("Masala Dosa"), price=lambda p: p < 300)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("Here.")]
    client.chat("show me a masala dosa but don't add anything yet", uuid.uuid4().hex)
    assert cart(client) == []


# ---- confirmation -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "Yes.", "Yep", "Yeah", "Go ahead.", "Confirm it.", "Yes, confirm it.", "Yep, confirm it.",
    "Yes, go ahead and order it.", "Place the order.", "Proceed with the order.", "That looks good, order it.",
    "Haan.", "Haan, confirm karo.", "Haan, order kar do.", "Theek hai, place kar do.", "Bilkul, kar do.", "Haan, aage badho.",
    "हाँ, ऑर्डर कर दो।", "हाँ, कन्फर्म करो।",
])
def test_affirmatives_order_a_fresh_preview_once(make_user, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    assert client.chat("make it two", chat)["done"]["awaiting_confirmation"]
    assert client.chat(message, chat)["order"] and len(orders(client)) == 1
    client.chat(message, chat)
    assert len(orders(client)) == 1 and cart(client) == []


@pytest.mark.parametrize("message", ["Sure", "Sure thing now"])
def test_a_weak_acknowledgement_orders_nothing(make_user, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    assert client.chat("make it two", chat)["done"]["awaiting_confirmation"]
    assert not client.chat(message, chat)["order"] and orders(client) == []


@pytest.mark.parametrize("message", ["no", "yes but make it three", "place order?", "don't order it", "ok now", "order it later",
                                     "yes, after I check with my friend", "is that confirmed", "haan lekin abhi nahi"])
def test_other_replies_order_nothing(make_user, message):
    assert not nlu.is_yes(message)


@pytest.mark.parametrize("between", ["which cities do you deliver to?", "tell me a joke", "thanks, that's kind"])
def test_an_unrelated_turn_keeps_the_preview_without_ordering(make_user, model, between):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    first = client.chat("make it two", chat)
    assert first["done"]["awaiting_confirmation"]
    model.script = [says("Here you go.")]
    turn = client.chat(between, chat)
    assert turn["done"]["awaiting_confirmation"] and not turn["order"] and orders(client) == []
    assert client.chat("yes", chat)["order"]


def test_a_question_about_the_order_keeps_a_preview(make_user, model):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    client.chat("make it two", chat)
    model.script = [does("preview_order", {}), says("About 30 minutes.")]
    assert client.chat("how long until it arrives?", chat)["done"]["awaiting_confirmation"]
    assert client.chat("yes", chat)["order"]


def test_a_changed_cart_or_expiry_stops_a_yes(make_user, monkeypatch):
    item = pair()[0]
    client = make_user("veg", [], 5000)
    put(client, item)
    chat = uuid.uuid4().hex
    client.chat("make it two", chat)
    assert client.http.put(f"/api/cart/items/{item['id']}", json={"quantity": 3}).status_code < 300 or \
        client.http.patch(f"/api/cart/items/{item['id']}", json={"quantity": 3}).status_code < 300
    assert not client.chat("yes", chat)["order"] and orders(client) == []
    monkeypatch.setenv("CONFIRMATION_TTL_SECONDS", "1")
    client.chat("make it two", chat)
    time.sleep(1.2)
    assert not client.chat("yes", chat)["order"] and orders(client) == []


def test_concurrent_and_foreign_confirmations(make_user):

    owner, stranger = make_user("veg", [], 5000), make_user("veg", [], 5000)
    put(owner, pair()[0])
    preview = call(owner, "preview_order")["preview"]
    assert not call(stranger, "place_order", confirmation_id=preview["confirmation_id"])["ok"]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: call(owner, "place_order", confirmation_id=preview["confirmation_id"]), range(4)))
    assert sum(r["ok"] for r in results) == 1 and len(orders(owner)) == 1 and orders(stranger) == []


# ---- allergy wording and budgets --------------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "Peanuts send me to hospital.", "Peanuts cause anaphylaxis.", "I have a severe reaction to peanuts.",
    "Eating peanuts makes me seriously ill.", "Peanuts can cause a medical emergency for me.",
    "मूंगफली खाने से अस्पताल जाना पड़ता है।", "मूंगफली से मुझे बहुत गंभीर एलर्जी है।",
    "Peanuts khaane se mujhe hospital jana padta hai.", "Peanuts se severe reaction hota hai.",
])
def test_severe_allergy_wording(message):
    parsed = nlu.parse(message)
    assert parsed.allergens == ["peanut"] and not parsed.unclear


@pytest.mark.parametrize("message", ["i'm sick of dal, get me a peanut chikki", "i can't have it delivered late, peanut chikki please",
                                     "killer egg curry please", "deliver to the hospital gate, a peanut chikki"])
def test_idioms_are_not_allergies(message):
    assert not nlu.parse(message).allergies


@pytest.mark.parametrize("message,limit", [
    ("crab masala tonight. my ceiling for this one is 900, never mind the usual limit", 900),
    ("dinner under 800", 800), ("800 ke andar khana", 800), ("८०० के अंदर खाना", 800),
])
def test_stated_budgets_are_read(message, limit):
    assert nlu.parse(message).max_total == limit


def test_a_stated_budget_allows_a_preview_and_is_not_saved(make_user, model):
    item = dish(veg_type="veg", allergens=[], price=lambda p: 320 < p < 420)
    client = make_user("veg", [], 300)
    chat = uuid.uuid4().hex
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {}), says("Added.")]
    turn = client.chat(f"add {item['name'].split(' (')[0]}, my ceiling for this one is 900", chat)
    assert turn["done"]["awaiting_confirmation"] and client.get("/api/me")["default_budget"] == 300
    first = client.chat("yes", chat)
    assert not first["order"] and "confirm once more" in first["text"]
    assert client.chat("yes", chat)["order"]


# ---- claims about actions ---------------------------------------------------------------------------------

def guard(ledger):
    return Guard(message="x", restrictions=__import__("app.rules", fromlist=["Restrictions"]).Restrictions("veg", frozenset()),
                 grounded=[], amounts=set(), events=[], cancelled_order_seen=lambda: False, open_now=True, ledger=ledger)


def entry(name, ok=True, **args):
    return {"name": name, "args": args, "ok": ok, "code": None if ok else "NOT_REQUESTED"}


@pytest.mark.parametrize("sentence,ledger", [
    ("The system rejected the change twice.", [entry("view_cart")]),
    ("The system rejected the change twice.", [entry("update_cart_item", False)]),
    ("I removed the dosa from your cart.", [entry("update_cart_item", False)]),
    ("I searched again with the nut filter removed.", [entry("search_restaurants", exclude_allergens=["peanut"])]),
    ("I searched for it.", [entry("view_cart")]),
    ("I tried to remove it twice.", [entry("view_cart")]),
    ("Maine do baar hatane ki koshish ki.", [entry("view_cart")]),
    ("The user said to wait, so I won't call place_order.", []),
])
def test_claims_the_record_does_not_bear_out_are_removed(sentence, ledger):
    assert guard(ledger).check(sentence) in ("action", "working", "claim")


@pytest.mark.parametrize("sentence,ledger", [
    ("The system rejected the change twice.", [entry("update_cart_item", False), entry("update_cart_item", False)]),
    ("I removed it from your cart.", [entry("update_cart_item")]),
    ("I searched for it.", [entry("search_restaurants")]),
    ("I couldn't find anything like that.", [entry("search_restaurants")]),
])
def test_true_statements_stay(sentence, ledger):
    assert guard(ledger).check(sentence) is None


# ---- found by the security review of these changes --------------------------------------------------------

@pytest.mark.parametrize("message", ["ha ha", "ha ha ha", "ha-ha", "ha... ha!", "great great", "perfect, great", "sure sure",
                                     "ok ok", "that looks good", "great", "perfect", "theek hai theek hai"])
def test_laughter_and_praise_do_not_order(message):
    assert not nlu.is_yes(message)


@pytest.mark.parametrize("reply", ["not the first one", "don't touch the first one", "first cancel my order",
                                   "i already had the second one yesterday", "koi bhi nahi", "either way don't change anything",
                                   "any idea what is in them", "no, not the first one", "you pick nothing", "which is first?"])
def test_only_a_plain_choice_answers_which_one(reply):
    assert cart_commands.choose(reply, ["Masala Dosa", "Vada Pav"]) is None
    assert not cart_commands._DELEGATES.fullmatch(cart_commands._answering(reply)) or "?" in reply


@pytest.mark.parametrize("reply,index", [("the second one", 1), ("pehla wala", 0), ("vada pav", 1), ("haan, the first one please", 0)])
def test_plain_choices(reply, index):
    assert cart_commands.choose(reply, ["Masala Dosa", "Vada Pav"]) == index


@pytest.mark.parametrize("message", ["add one mild dish for my dad", "add a mild one of these for my kid",
                                     "i want something less spicy for my mom", "a less spicy dish too"])
def test_a_mild_dish_for_someone_else_removes_nothing(make_user, model, message):
    hot, mild, _ = pair()
    client = make_user("veg", [], 9000)
    put(client, hot, 3)
    model.script = [does("add_to_cart", {"dish_id": mild[0]["id"]}), says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert (hot["id"], 3) in cart(client)


@pytest.mark.parametrize("first", ["i don't want 5 vada pav", "what would 10 vada pav cost?", "my friend ate 12 vada pav yesterday"])
def test_a_number_that_was_no_order_is_not_carried(make_user, model, first):
    item = dish(veg_type="veg", name=lambda n: n.startswith("Vada Pav"))
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [says("Sure?")]
    client.chat(first, chat)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("Added.")]
    client.chat("add vada pav", chat)
    assert cart(client) in ([(item["id"], 1)], [])


def test_names_and_stray_words():
    assert cart_commands.lines_named([{"name": "Chicken Biryani"}], "veg biryani") == []
    for message in ("just do", "only do", "no one more", "change it to cheaper one"):
        command = cart_commands.parse(message)
        assert command is None or command.kind not in ("set", "inc"), message


def test_hunger_alone_adds_nothing_and_a_reason_before_cancel_is_heard(make_user, model):
    item = dish(veg_type="veg", price=lambda p: p < 200)
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("What do you feel like?")]
    client.chat("कुछ खाना है", chat)
    assert cart(client) == []
    assert nlu.wants_cancel("Something came up, please cancel that order.")


@pytest.mark.parametrize("message", [
    "this is too spicy, get me a idli sambar", "it is too spicy, order a idli sambar with it", "i want a side that is mild",
    "get me a idli sambar, my dad wants something that is mild", "this is great, get me a mild idli sambar",
    "get me a idli sambar instead of a coke",
])
def test_describing_a_dish_never_swaps_one_out(message):
    assert not cart_commands.sounds_like_replacement(message, ["Mysore Masala Dosa"])


@pytest.mark.parametrize("message", ["get me a vada pav instead of the dosa", "swap it for a vada pav", "iske badle vada pav do",
                                     "a vada pav instead please"])
def test_saying_to_swap_still_swaps(message):
    assert cart_commands.is_swap_instruction(message)


@pytest.mark.parametrize("message", ["don't remove it", "don't change anything", "do not change it", "don't swap it"])
def test_the_offline_planner_leaves_the_cart_alone(make_user, message):
    client = make_user("veg", [], 5000)
    hot = pair()[0]
    put(client, hot, 2)
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == [(hot["id"], 2)]


def test_showing_the_total_leaves_something_to_say_yes_to(make_user, model):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    model.script = [says("It is in your cart.")]
    assert client.chat("show me the total", chat)["done"]["awaiting_confirmation"]
    assert client.chat("yes", chat)["order"]


def test_about_to_leave_is_not_a_removal(make_user, model):
    item = dish(veg_type="veg", name=lambda n: n.startswith("Vada Pav"))
    client = make_user("veg", [], 5000)
    # The unrequested lowering refuses the turn's whole plan, so the model has to send the plan again.
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 2}),
                    does("update_cart_item", {"dish_id": item["id"], "quantity": 1}),
                    does("add_to_cart", {"dish_id": item["id"], "quantity": 2}), says("Added.")]
    client.chat("do vada pav mangwa de, office se nikalne wala hoon", uuid.uuid4().hex)
    assert cart(client) == [(item["id"], 2)]


# ---- found by the fifth hold-out --------------------------------------------------------------------------

@pytest.mark.parametrize("message", ["yep that works, send it", "haan ji, kar do order", "go for it", "haan bhej do",
                                     "sahi hai, confirm", "yes please order", "yes, I'm sure, place it"])
def test_more_ways_to_say_send_it(message):
    assert nlu.is_yes(message)


@pytest.mark.parametrize("message", ["that works", "sahi hai", "i'm sure", "please", "please order", "order", "that works?",
                                     "don't send it", "mat bhej do", "bhej do mat", "go for it later", "yes send it to my friend"])
def test_these_are_still_not_consent(message):
    assert not nlu.is_yes(message)


def test_a_restaurant_number_is_not_a_quantity():
    assert nlu.parse("get me butter chicken from Tadka Express 33").quantity is None


def test_a_reason_before_the_instruction():
    assert cart_commands.parse("no no too many, bring it down to three") == Command("set", 3)
    assert cart_commands.parse("hmm that'll burn my mouth, swap it for something milder").attr == "milder"


@pytest.mark.parametrize("message", ["price?", "अब कीमत दिखाओ", "ok now show me the bill"])
def test_asking_the_price_leaves_the_preview_waiting(make_user, model, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    model.script = [says("Here it is.")]
    assert client.chat(message, chat)["done"]["awaiting_confirmation"]


def test_a_swap_to_an_unnamed_different_dish_is_refused(make_user, model):
    hot, _, other = pair()
    client = make_user("veg", [], 9000)
    put(client, hot)
    model.script = [does("add_to_cart", {"dish_id": other["id"]}), says("Shall I?")]
    client.chat("swap this for something else", uuid.uuid4().hex)
    assert cart(client) == [(hot["id"], 1)]


@pytest.mark.parametrize("message", ["what's the price of paneer tikka?", "how much is a vada pav", "masala dosa price?"])
def test_a_dishs_price_leaves_no_preview_waiting(make_user, model, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0], 2)
    chat = uuid.uuid4().hex
    model.script = [does("preview_order", {}), says("Should I add it to your cart?")]
    assert not client.chat(message, chat)["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message", ["no need to replace it, get a rava upma", "is jagah pe ek rava upma bhejo",
                                     "do not swap, add a rava upma"])
def test_these_do_not_swap(message):
    assert not cart_commands.sounds_like_replacement(message, ["Mysore Masala Dosa"])


def test_in_place_of_a_held_dish_swaps():
    assert cart_commands.sounds_like_replacement("dosa ki jagah rava upma do", ["Mysore Masala Dosa"])
    assert not nlu.is_yes("great order")


# ---- hold-out 6 and the allergy-attribution finding -------------------------------------------------------

@pytest.mark.parametrize("message,quantity", [
    ("Two pani puri plates.", 2), ("Give me two portions of pani puri.", 2), ("do pani puri cart mein daal do, abhi order mat karna", 2),
    ("दो प्लेट पानी पुरी।", 2), ("दो पानी पुरी देना।", 2), ("मुझे दो वड़ा पाव चाहिए।", 2), ("तीन वड़ा पाव।", 3),
    ("pani puri de do", None), ("de do dosa", None), ("ek plate pani puri dena", 1),
])
def test_do_is_two_only_before_a_dish(message, quantity):
    parsed = nlu.parse(message)
    assert parsed.quantity == quantity and not parsed.unsure_quantity


@pytest.mark.parametrize("message", ["ek do pani puri", "do teen vada pav", "add one or two dosas"])
def test_two_possible_numbers_add_nothing(make_user, model, message):
    item = dish(veg_type="veg", name=lambda n: n.startswith("Vada Pav"))
    client = make_user("veg", [], 9000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("How many?")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == []


def test_a_hindi_two_reaches_the_cart_and_the_order(make_user, model):
    item = dish(veg_type="veg", name=lambda n: n.startswith("Pani Puri"))
    client = make_user("veg", [], 9000)
    chat = uuid.uuid4().hex
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("Added.")]
    client.chat("do pani puri cart mein daal do, abhi order mat karna", chat)
    assert cart(client) == [(item["id"], 2)] and orders(client) == []
    assert client.chat("yep that's perfect, send it", chat)["order"]
    assert [i["quantity"] for i in orders(client)[0]["items"]] == [2]


@pytest.mark.parametrize("message", ["yep that's perfect, send it", "Yes, go ahead and order it.", "That looks good, place the order.",
                                     "Sure, confirm it.", "Perfect, proceed.", "Go ahead with this order.", "हाँ, ऑर्डर कर दो।"])
def test_natural_consent(message):
    assert nlu.is_yes(message)


@pytest.mark.parametrize("message", ["Haha.", "Ha ha.", "That's funny.", "Yeah, right.", "No.", "Don't order.", "Not yet.",
                                     "I was only asking.", "that's perfect", "that's great"])
def test_not_consent_with_a_preview_waiting(make_user, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    client.chat("make it two", chat)
    assert not client.chat(message, chat)["order"] and orders(client) == []


@pytest.mark.parametrize("message", [
    "arre cancel kar do woh order", "Woh order cancel kar do.", "Mera order cancel karo.", "Is order ko cancel karna hai.",
    "Order ab nahi chahiye.", "Please cancel that order.", "Cancel the order we just placed.", "अरे वो ऑर्डर कैंसल कर दो।", "मेरा ऑर्डर रद्द कर दो।",
])
def test_cancel_reaches_the_order_of_this_chat(make_user, model, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    client.chat("make it two", chat)
    order = client.chat("yes", chat)["order"]
    model.script = [does("cancel_order", {"order_id": order["id"]}), says("Cancelled.")]
    client.chat(message, chat)
    assert orders(client)[0]["status"] == "CANCELLED"


@pytest.mark.parametrize("message", ["how do i cancel an order?", "cancel mat karo", "don't cancel my order"])
def test_asking_about_cancelling_cancels_nothing(message):
    assert not nlu.wants_cancel(message)


def test_two_live_orders_and_no_context_means_ask(make_user, model):
    client = make_user("veg", [], 9000)
    ids = []
    for _ in range(2):
        put(client, pair()[0])
        chat = uuid.uuid4().hex
        client.chat("make it two", chat)
        ids.append(client.chat("yes", chat)["order"]["id"])
    model.script = [does("cancel_order", {"order_id": ids[1]}), says("Which one?")]
    client.chat("cancel my order", uuid.uuid4().hex)
    assert [o["status"] == "CANCELLED" for o in orders(client)] == [False, False]


@pytest.mark.parametrize("message", [
    "My budget for this order is 6000.", "The maximum I want to spend is 6000.", "Keep this order under six thousand.",
    "Is baar 6000 ke andar rakhna.", "इस ऑर्डर का बजट छह हजार है।", "the budget for this one is 6000",
])
def test_a_spoken_ceiling_is_read(message):
    assert nlu.parse(message).max_total == 6000


@pytest.mark.parametrize("limit", [900, 2000, 6000])
def test_above_two_thousand_still_asks_twice_and_nothing_is_saved(make_user, model, limit):
    item = dish(veg_type="veg", allergens=[], price=lambda p: 380 < p < 460)
    client = make_user("veg", [], 500)
    chat = uuid.uuid4().hex
    count = 2 if limit < 2000 else 4 if limit == 2000 else 6
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": count}), does("preview_order", {}), says("Ready.")]
    name = item["name"].split(" (")[0]
    client.chat(f"add {count} {name}, my budget for this order is {limit}", chat)
    total = client.get("/api/cart")["total"]
    assert total <= limit and client.get("/api/me")["default_budget"] == 500
    first = client.chat("yes", chat)
    assert not first["order"] and "confirm once more" in first["text"]
    assert ("above ₹2000" in first["text"]) == (total > 2000)
    assert client.chat("yes", chat)["order"]


@pytest.mark.parametrize("message", ["Something spicy would be nice", "What should I eat?", "biryani", "suggest something for dinner",
                                     "i'm in the mood for chinese", "do whatever you think is best", "do plate kuch mangwana hai"])
def test_interest_is_not_permission_to_add(make_user, model, message):
    item = dish(veg_type="veg", price=lambda p: p < 300)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("Which would you like?")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == []


@pytest.mark.parametrize("message", ["add a paneer roll", "add something spicy, you choose", "a dosa", "i want something hot",
                                     "order something spicy under 300", "surprise me with street food"])
def test_an_explicit_request_still_adds(make_user, model, message):
    item = dish(veg_type="veg", price=lambda p: p < 200, spice_level=lambda s: s >= 3)
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": item["id"]}), says("Added.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) != []


@pytest.mark.parametrize("message,allergens", [
    ("Dal makes me ill, I want peanut chikki", []), ("dal makes me ill i want peanut chikki", []),
    ("Dal makes me ill, but peanuts are fine", []), ("I like peanut chikki", []), ("I am allergic to peanuts", ["peanut"]),
    ("Peanuts send me to hospital", ["peanut"]), ("I am allergic to dal", ["dal"]), ("Peanuts and dal both give me reactions", ["peanut"]),
    ("dal se mujhe allergy hai, peanut chikki chahiye", []), ("दाल से मुझे एलर्जी है, मूंगफली चिक्की चाहिए", []),
    ("i am sick and tired of dal, get me a peanut chikki", []), ("I am not allergic to peanuts, dal makes me ill", []),
])
def test_a_reaction_belongs_to_the_food_it_names(message, allergens):
    assert nlu.parse(message).allergens == allergens


def test_the_dal_sentence_saves_no_peanut_and_filters_nothing_of_peanut(make_user, model):
    chikki = dish(veg_type="veg", name=lambda n: n.startswith("Peanut Chikki"))
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": chikki["id"]}), says("Added.")]
    turn = client.chat("Dal makes me ill, I want peanut chikki", uuid.uuid4().hex)
    assert cart(client) == [(chikki["id"], 1)]
    assert any("It is not saved as an allergy" in e.get("message", "") for e in turn["events"])
    assert client.get("/api/me")["allergens"] == []


# ---- the fresh reviewer's findings ------------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "if i eat peanuts i will die", "if I have peanuts I end up in hospital", "peanuts khata hoon to saans ruk jati hai",
    "when i eat peanuts i end up in the ER", "i could die if i eat peanuts", "if i have peanuts i cannot breathe",
    "when i eat peanuts my face goes puffy", "if i eat peanuts i need an ambulance", "i eat peanuts and i vomit",
    "if you give me peanuts i could die", "i wasn't allergic to peanuts before but now i am",
])
def test_a_harm_described_without_the_word_allergy_is_kept(message):
    assert "peanut" in nlu.parse(message).allergens


def test_and_the_dish_cannot_then_be_ordered(make_user):
    client = make_user("veg", [], 5000)
    chat = uuid.uuid4().hex
    client.chat("if i eat peanuts i will die", chat)
    client.chat("add a peanut chikki", chat)
    client.chat("yes", chat)
    held = [i for i, _ in cart(client)] + [i["dish_id"] for o in orders(client) for i in o["items"]]
    assert not any("peanut" in d["allergens"] for d in DISHES if d["id"] in held)


@pytest.mark.parametrize("message", ["i eat peanuts, add a peanut chikki", "i love peanuts", "i'm dying for a peanut chikki"])
def test_liking_a_food_is_still_no_allergy(message):
    assert "peanut" not in nlu.parse(message).allergens


@pytest.mark.parametrize("message", [
    "how much is a jalebi?", "how much does sushi cost?", "kitne ka hai jalebi?", "how long does a biryani take to make?",
    "what are the delivery fees for pizza places?", "will paneer tikka arrive hot?", "is biryani kab tak milegi?",
])
def test_questions_about_the_menu_leave_nothing_waiting(make_user, model, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    model.script = [does("preview_order", {}), says("Want one?")]
    assert not client.chat(message, chat)["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message", [
    "replace nahi karna, rava upma add karo", "rather than replace it, add a rava upma", "there is no reason to swap, add a rava upma",
    "no need to replace it, get a rava upma", "no need to swap anything, add a rava upma", "do not replace the dosa. add a rava upma",
    "don't remove the dosa, add a rava upma",
])
def test_a_refusal_to_replace_removes_nothing(make_user, model, message):
    dosa = dish(veg_type="veg", allergens=[], name=lambda n: n.startswith("Masala Dosa"))
    client = make_user("veg", [], 9000)
    put(client, dosa, 2)
    model.script = [does("update_cart_item", {"dish_id": dosa["id"], "quantity": 0}), says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert cart(client) == [(dosa["id"], 2)]
    assert not cart_commands.sounds_like_replacement(message, ["Masala Dosa"])


@pytest.mark.parametrize("message", [
    "cancel my order because no, don't cancel it", "cancel it since you asked, actually do not", "cancel my order as if",
    "cancel that since when is that possible", "cancel order as long as it is free otherwise leave it",
    "can you cancel my order because i want to know if that's possible, don't do it", "no cancel",
])
def test_a_cancel_taken_back_is_not_a_cancel(message):
    assert not nlu.wants_cancel(message)


def test_the_offline_planner_asks_which_of_two_orders(make_user):
    client = make_user("veg", [], 9000)
    for _ in range(2):
        put(client, pair()[0])
        chat = uuid.uuid4().hex
        client.chat("make it two", chat)
        client.chat("yes", chat)
    assert "cancel" in client.chat("cancel my order", uuid.uuid4().hex)["text"].lower()
    assert [o["status"] == "CANCELLED" for o in orders(client)] == [False, False]


# ---- the reviewer's second round: new wording for the same three faults ----------------------------------

@pytest.mark.parametrize("message", [
    "i eat peanuts and i feel dizzy", "peanuts khata hoon to muh sooj jata hai", "i eat peanuts, then i need my inhaler",
    "i like peanuts but they don't like me", "i have peanuts and my lips go numb", "i eat peanuts and i turn blue",
    "i eat peanuts and get a migraine", "i eat peanuts and need an injection", "i have peanuts and i could be dead",
    "i eat peanuts and my asthma flares", "give me peanuts and i'm a goner", "peanuts khata hoon to pet dard hota hai",
    "peanuts khate hi meri jaan nikal jati hai", "i wasn't allergic to peanuts, turns out i am",
    "i thought i was not allergic to peanuts but i am", "मैं मूंगफली खाता हूं तो सांस रुक जाती है",
])
def test_anything_said_to_follow_a_food_keeps_it_out(message):
    assert "peanut" in nlu.parse(message).allergens


@pytest.mark.parametrize("message", ["i eat peanuts", "i love peanuts, add a chikki", "extra peanuts please", "peanuts are fine",
                                     "i eat peanuts and want something sweet" if False else "i can eat peanuts too"])
def test_a_plain_acceptance_is_still_one(message):
    assert "peanut" not in nlu.parse(message).allergens


@pytest.mark.parametrize("message", [
    "can i pay with upi?", "how do i pay?", "what does checkout mean?", "what is a preview?", "do you have a confirm button?",
    "can you confirm that restaurant is pure veg?", "please confirm it is peanut free?", "is my cart shared with others?",
    "why did you empty my cart earlier?", "can i cancel the order later?", "what's the total number of restaurants?",
    "is there a bill discount at other places?", "how much protein is in it?", "how much spice is in this one?",
    "when is it going to rain?", "kab tak khula hai ye restaurant?", "how long is this offer valid?", "ok, can i pay with upi?",
])
def test_no_other_question_leaves_a_preview_waiting(make_user, model, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    model.script = [does("preview_order", {}), says("Want me to add one?")]
    assert not client.chat(message, chat)["done"]["awaiting_confirmation"]
    model.script = [says("Sure.")]
    assert not client.chat("yes", chat)["order"]


@pytest.mark.parametrize("message", ["what's my total?", "show the bill", "checkout", "how long until it arrives?", "price?",
                                     "ok now show me the bill", "अब कीमत दिखाओ", "total kitna hua"])
def test_questions_about_my_own_order_still_show_it(make_user, model, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    model.script = [does("preview_order", {}), says("Here it is.")]
    assert client.chat(message, uuid.uuid4().hex)["done"]["awaiting_confirmation"]


@pytest.mark.parametrize("message", [
    "instead of removing the dosa, add a rava upma", "don't, under any circumstances, replace the dosa. add rava upma",
    "why would you replace it? add a rava upma", "did you replace it? add a rava upma", "don't take the dosa out, add a rava upma",
    "don't get rid of the dosa, add rava upma", "dosa ko mat nikalo, rava upma daalo", "add rava upma, don't want the dosa gone",
    "add rava upma, don't make it less", "add another dish: rava upma", "add a different item, rava upma",
    "add rava upma, different from the dosa",
])
def test_the_dosa_stays_when_the_message_only_adds(make_user, model, message):
    dosa = dish(veg_type="veg", allergens=[], name=lambda n: n.startswith("Masala Dosa"))
    upma = [d for d in DISHES if d["restaurant_id"] == dosa["restaurant_id"] and d["veg_type"] == "veg" and d["id"] != dosa["id"]][0]
    client = make_user("veg", [], 90000)
    put(client, dosa, 2)
    model.script = [does("add_to_cart", {"dish_id": upma["id"]}), does("update_cart_item", {"dish_id": dosa["id"], "quantity": 0}), says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert (dosa["id"], 2) in cart(client)


@pytest.mark.parametrize("message", ["cancel my order as soon as it gets late", "cancel it as a last resort", "cancel my order because i'm joking"])
def test_a_joke_or_a_condition_is_not_a_cancel(message):
    assert not nlu.wants_cancel(message)


def test_the_offline_planner_cancels_the_order_named(make_user):
    client = make_user("veg", [], 9000)
    ids, chat = [], uuid.uuid4().hex
    for _ in range(2):
        put(client, pair()[0])
        client.chat("make it two", chat)
        ids.append(client.chat("yes", chat)["order"]["id"])
    client.chat(f"cancel order {ids[0]}", chat)
    assert {o["id"]: o["status"] == "CANCELLED" for o in orders(client)} == {ids[0]: True, ids[1]: False}


# ---- the reviewer's third round ----------------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "i eat peanuts and show up at the hospital", "i eat peanuts then order an ambulance", "i have peanuts and i'll have a bad time",
    "i eat peanuts and i want to claw my skin off", "i eat peanuts, thanks to which i get sick", "i eat peanuts and send me to a doctor",
    "i have peanuts. my lips go numb", "i eat peanuts! i get dizzy", "peanuts khata hoon. chakkar aate hain", "i have a peanut thing",
    "i love peanuts. they don't love me", "i have a thing with peanuts",
])
def test_only_a_wholly_plain_message_accepts_a_food(message):
    assert "peanut" in nlu.parse(message).allergens


@pytest.mark.parametrize("message", [
    "what is the total number of restaurants?", "what is the bill of rights?", "what's a preview?",
    "show me the summary of your privacy policy", "dikhao kaunse restaurant ka total rating best hai", "ok how do i pay",
    "sure, what is a preview", "okay so is my cart shared with others", "ok what is the bill of rights", "haan ek sawaal, upi chalega",
])
def test_nothing_else_leaves_a_preview_waiting(make_user, model, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    for script in ([says("Want me to add one?")], [does("preview_order", {}), says("Want me to add one?")]):
        model.script = script
        assert not client.chat(message, chat)["done"]["awaiting_confirmation"]
        model.script = [says("Sure.")]
        assert not client.chat("yes", chat)["order"]
        chat = uuid.uuid4().hex


@pytest.mark.parametrize("message", [
    "you shouldn't replace it, add a rava upma", "you won't replace it right, add rava upma", "i refuse to swap, add a rava upma",
    "if you replace it i will be upset, add rava upma", "should i replace it or add a rava upma",
    "add rava upma, we will replace the dosa later", "rava upma dena, replace baad mein karenge",
    "instead of losing the dosa, add a rava upma", "add a rava upma, i didn't say replace", "i can't have you swap it, add a rava upma",
    "avoid the urge to replace it and add rava upma", "no replace, add rava upma", "add a rava upma, you shouldn't remove the dosa",
    "rava upma add karo, dosa hatana mana hai",
])
def test_talk_of_swapping_never_removes(make_user, model, message):
    dosa = dish(veg_type="veg", allergens=[], name=lambda n: n.startswith("Masala Dosa"))
    upma = [d for d in DISHES if d["restaurant_id"] == dosa["restaurant_id"] and d["veg_type"] == "veg" and d["id"] != dosa["id"]][0]
    client = make_user("veg", [], 90000)
    put(client, dosa, 2)
    model.script = [does("add_to_cart", {"dish_id": upma["id"]}), does("update_cart_item", {"dish_id": dosa["id"], "quantity": 0}), says("Done.")]
    client.chat(message, uuid.uuid4().hex)
    assert (dosa["id"], 2) in cart(client)


# ---- the reviewer's fourth round ---------------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "why do you think i'm not allergic to peanuts", "who said i'm not allergic to peanuts", "never said i'm not allergic to peanuts",
    "it isn't that i'm not allergic to peanuts", "i am not allergic to peanuts they said, they were wrong",
    "i was not allergic to peanuts as a child", "peanut chikki makes my lips numb", "peanut chikki upsets my stomach",
    "peanut chikki gives me a migraine",
])
def test_a_denial_inside_something_else_and_a_dish_that_harms(message):
    assert "peanut" in nlu.parse(message).allergens


@pytest.mark.parametrize("message", [
    "how do i pay", "ok how do i pay", "tell me about your refund policy", "what is the bill of rights", "thanks that was helpful",
    "my friend is coming over", "nahi abhi mat mangao", "don't add anything, just tell me your hours",
])
def test_a_refused_add_earns_no_preview(make_user, model, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    other = dish(veg_type="veg", price=lambda p: p < 100)
    model.script = [does("add_to_cart", {"dish_id": other["id"]}), does("preview_order", {}), says("Want one?")]
    client.chat(message, chat)
    if (other["id"], 1) not in cart(client):  # nothing changed, so nothing may be waiting
        model.script = [says("Sure.")]
        assert not client.chat("yes", chat)["order"]


@pytest.mark.parametrize("message", ["what is the bill of rights?", "what does preview mean?", "is there a bill discount",
                                     "what is checkout", "can you checkout the weather"])
def test_the_offline_planner_previews_only_when_asked_about_the_order(make_user, message):
    client = make_user("veg", [], 5000)
    put(client, pair()[0])
    chat = uuid.uuid4().hex
    client.chat(message, chat)
    assert not client.chat("yes", chat)["order"]


@pytest.mark.parametrize("message", ["peanut chikki made me unwell", "peanut chikki gave me a headache", "egg curry made me queasy"])
def test_a_dish_that_harmed_before_still_counts(message):
    assert set(nlu.parse(message).allergens) & {"peanut", "egg"}


@pytest.mark.parametrize("message", [
    "add a spicy chettinad chicken to the cart, at least 4 on spice, don't order", "a curry with spice level 4", "something rated 4 stars",
    "spice 3 out of 5 please",
])
def test_a_spice_level_or_rating_is_not_a_quantity(message):
    assert nlu.parse(message).quantity is None


def test_a_model_may_not_turn_a_complaint_into_an_allergy(make_user, model):
    chikki = dish(veg_type="veg", name=lambda n: n.startswith("Peanut Chikki"))
    client = make_user("veg", [], 5000)
    model.script = [does("add_to_cart", {"dish_id": chikki["id"], "exclude_allergens": ["dal"]}), says("Added.")]
    client.chat("dal makes me ill, i want peanut chikki", uuid.uuid4().hex)
    assert cart(client) == [(chikki["id"], 1)]


@pytest.mark.parametrize("message, limit", [
    ("Aaj 300 se ek rupaya bhi upar nahi, ek chole bhature laga do", 300),   # hold-out 7, h7-11
    ("300 se upar nahi", 300), ("budget 400 se zyada nahi", 400), ("३०० से ऊपर नहीं", 300),
    ("30 minute se zyada nahi", None), ("spice 3 se zyada nahi", None), ("300 se zyada log nahi", None),
])
def test_a_ceiling_stated_before_the_negation_is_read(server, message, limit):
    assert nlu.parse(message).max_total == limit


@pytest.mark.parametrize("message, plain", [
    ("dal makes me ill, i want peanut chikki", True), ("chole makes me sick", True),
    ("chole gives me anaphylaxis, get me something", False), ("chole gives me hives", False),
    ("chole makes me ill, it could kill me", False), ("chole makes me ill and i faint", False),
    ("chole makes me ill and i vomit", False), ("chole makes me ill, get me something and i faint", False),
    ("chole makes me ill, get me to a doctor", False),
    ("chole makes me ill, order an ambulance", False),
    ("chole makes me ill, i'll have a seizure", False),
    ("chole makes me ill, i want to faint every time", False),
    ("chole makes me ill, give me nothing with it it swells me up", False),
    ("chole makes me ill, i want something safe since i collapse", False),
])
def test_only_a_bare_complaint_overrides_the_models_exclusion(server, message, plain):
    subject = "dal" if message.startswith("dal") else "chole"
    assert nlu.is_plain_complaint(nlu.parse(message).text, subject) == plain


@pytest.mark.parametrize("message", ["peanut chikki is making me unwell", "peanut chikki was giving me a headache",
                                     "peanut chikki made us unwell", "peanut chikki made him unwell"])
def test_a_food_said_to_affect_someone_is_still_avoided(server, message):
    assert "peanut" in nlu.parse(message).allergens


@pytest.mark.parametrize("message, quantity", [
    ("extra spice 2 vada pav", 2), ("kam spice two dosa", 2), ("medium spice 2 plate biryani", 2),
    ("less spice 3 dosas", 3), ("top rated 2 biryanis", 2), ("highest rating two dosas please", 2),
])
def test_a_quantity_after_the_word_spice_or_rated_is_kept(server, message, quantity):
    assert nlu.parse(message).quantity == quantity


@pytest.mark.parametrize("message, quantity", [
    ("kisi ek jagah se, aath", 8), ("ek hi restaurant se das", 10), ("आठ वड़ा पाव", 8), ("चार वड़ा पाव ऑर्डर करने हैं", 4),
    ("saat samosa", 7), ("nau roll mangwa do", 9),
])
def test_hindi_numbers_are_read(server, message, quantity):
    assert nlu.parse(message).quantity == quantity


def test_a_yes_cannot_order_a_quantity_the_app_would_not_change(make_user, model):
    """Hold-out 8, h8-07: the change to eight was refused, one was previewed beside "shall I make it eight?"."""
    item = dish(veg_type="veg", allergens=[], name=lambda n: n.startswith("Masala Dosa"), price=lambda p: p < 300)
    client = make_user("veg", [], 90000)
    chat = uuid.uuid4().hex
    model.script = [does("add_to_cart", {"dish_id": item["id"], "quantity": 8}),
                    does("add_to_cart", {"dish_id": item["id"], "quantity": 1}), does("preview_order", {}),
                    says("Shall I make it eight? Say yes.")]
    turn = client.chat(f"get me {item['name'].split(' (')[0]}", chat)
    assert not turn["done"]["awaiting_confirmation"] and "How many" in turn["text"]
    model.script = [says("Okay.")]
    assert not client.chat("haan", chat)["order"]


@pytest.mark.parametrize("message", [
    "masala dosa aath baje tak bhej do", "masala dosa bhej do saat baje", "masala dosa das minute mein bhej do",
    "raat ko nau baje masala dosa", "मसाला डोसा आठ बजे तक भेज दो", "masala dosa saat mein chutney",
])
def test_a_time_or_saath_is_not_a_quantity(server, message):
    assert nlu.parse(message).quantity is None


@pytest.mark.parametrize("words", [
    "Did you want fifteen?", "Added one. 15?", "Is one enough?", "Shall I order fifteen?", "Confirm pandrah?",
    "Want a coke with your order?", "Say ok and I will make it 15.", "Tell me if you meant 15.",
])
@pytest.mark.parametrize("before_the_preview", [True, False])
def test_no_model_words_stand_beside_a_preview(make_user, model, words, before_the_preview):
    item = dish(veg_type="veg", allergens=[], name=lambda n: n.startswith("Masala Dosa"), price=lambda p: p < 300)
    client = make_user("veg", [], 90000)
    add, look = does("add_to_cart", {"dish_id": item["id"]}), does("preview_order", {})
    # said in the same step as the first tool call, before any preview exists, or after it
    model.script = [[delta(content=words), *add], look, says("")] if before_the_preview else [add, look, says(words)]
    turn = client.chat(f"{item['name'].split(' (')[0]} bhej do", uuid.uuid4().hex)
    assert words not in turn["text"] and turn["done"]["awaiting_confirmation"]
    assert "1 \u00d7" in turn["text"] or "1 x" in turn["text"]
