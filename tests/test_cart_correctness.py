"""The final Stage 0 cart-correctness findings: a swap of some plates, a dish asked for by name beside the model's own
pick, lines nobody asked for, and an old cart shown after a change that was not made.

Every chat test drives run_turn -> LLMPlanner -> FastAPI -> Streamable HTTP MCP (apply_cart_changes) -> SQLite; only the
model is scripted, and it proposes what the live model proposed in the failing runs."""
from __future__ import annotations

import uuid

import pytest

from app.genie import cart_commands, cart_intent, nlu
from app.services import cart as cart_svc
from test_llm_planner import model  # noqa: F401
from test_stage0_final import PREVIEW, _add, _batch, _op, _uid, _update

CHICKEN, MUTTON, VEG = "D1678", "D1677", "D1676"  # one Mumbai restaurant; VEG has tree nuts


def _chat(make_user, budget=5000, allergens=()):
    return make_user("nonveg", list(allergens), budget, "Mumbai"), uuid.uuid4().hex


def _held(client):
    return sorted((i["dish_id"], i["quantity"]) for i in client.get("/api/cart")["items"])


def _say(client, chat, model, message, *steps):
    model.script = [*steps, "Here you go."]
    return client.chat(message, chat)


def _order(client, chat, turn):
    """The user's yes to the preview on screen, and what was then really ordered."""
    assert turn["preview"] and turn["done"]["awaiting_confirmation"], (turn["text"], turn["done"]["ledger"])
    shown = sorted((i["dish_id"], i["quantity"]) for i in turn["preview"]["cart"]["items"])
    done = client.chat("yes, place it", chat)
    assert done["order"], done["text"]
    (order,) = client.get("/api/orders")["orders"]
    lines = sorted((i["dish_id"], i["quantity"]) for i in order["items"])
    assert lines == shown and order["total"] == turn["preview"]["cart"]["total"]
    return lines


# --- swapping some of the plates --------------------------------------------------------------------------------
def _replace(old, new):
    return {"action": "replace", "dish_id": old, "new_dish_id": new}


SWAPS = {
    # message: (plates held, what the model sends, chicken and mutton afterwards)
    "lower-and-add": ("Swap one of those for a mutton biryani.", 2, [_update(CHICKEN, 1), _add(MUTTON)], (1, 1)),
    "one-batch": ("Swap one of those for a mutton biryani.", 2,
                  [_batch(_op("set_total", CHICKEN) | {"total_quantity": 1}, _op("add", MUTTON) | {"quantity_to_add": 1})], (1, 1)),
    "replace-op": ("Swap one of those for a mutton biryani.", 2, [_batch(_replace(CHICKEN, MUTTON))], (1, 1)),
    "add-only": ("Swap one of those for a mutton biryani.", 2, [_add(MUTTON)], (1, 1)),
    "two-of-three": ("Swap two of those for mutton biryani.", 3, [_update(CHICKEN, 1), _add(MUTTON, 2)], (1, 2)),
    "whole-line-add-only": ("Swap the chicken biryani for a mutton biryani.", 3, [_add(MUTTON)], (0, 3)),
    "whole-line-remove-add": ("Swap the chicken biryani for a mutton biryani.", 2, [_update(CHICKEN, 0), _add(MUTTON, 2)], (0, 2)),
    "hindi": ("Ek chicken biryani ki jagah mutton biryani kar do.", 3, [_update(CHICKEN, 2), _add(MUTTON)], (2, 1)),
}


@pytest.mark.parametrize("case", sorted(SWAPS))
def test_a_swap_moves_exactly_the_plates_named_and_is_what_gets_ordered(make_user, model, case):
    message, plates, step, (chicken, mutton) = SWAPS[case]
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, plates)
    version = client.get("/api/cart")["version"]
    turn = _say(client, chat, model, message, step, [PREVIEW])
    want = sorted(x for x in ((CHICKEN, chicken), (MUTTON, mutton)) if x[1])
    assert _held(client) == want, (turn["text"], turn["done"]["ledger"])
    assert client.get("/api/cart")["version"] == version + 1, "one transaction"
    assert _order(client, chat, turn) == want


# "some of the chicken in mutton's place": no number, and not a sentence code carries out by itself
SOME = "Kuch chicken biryani ki jagah mutton biryani kar do."

REFUSED_SWAPS = {
    "more-than-held": ("Swap three of those for a mutton biryani.", 2, [_update(CHICKEN, 0), _add(MUTTON, 3)]),
    "no-number-said": (SOME, 3, [_update(CHICKEN, 2), _add(MUTTON)]),
    "whole-line-for-one": ("Swap one of those for a mutton biryani.", 3, [_update(CHICKEN, 0), _add(MUTTON)]),
    "wrong-number-in": ("Swap one of those for a mutton biryani.", 3, [_update(CHICKEN, 2), _add(MUTTON, 2)]),
    "removal-without-the-new-dish": ("Swap one of those for a mutton biryani.", 2, [_update(CHICKEN, 1)]),
    "lowered-further-than-said": ("Swap one of those for a mutton biryani.", 3, [_update(CHICKEN, 1), _add(MUTTON)]),
    "dish-ruled-out": ("Swap one of those for a veg dum biryani.", 2, [_update(CHICKEN, 1), _add(VEG)]),
}


@pytest.mark.parametrize("case", sorted(REFUSED_SWAPS))
def test_a_swap_that_does_not_add_up_changes_nothing(make_user, model, case):
    message, plates, step = REFUSED_SWAPS[case]
    client, chat = _chat(make_user, allergens=["tree_nut"] if case == "dish-ruled-out" else ())
    cart_svc.add(_uid(client), CHICKEN, plates)
    before = client.get("/api/cart")
    turn = _say(client, chat, model, message, step, [PREVIEW])
    assert client.get("/api/cart") == before, (turn["text"], turn["done"]["ledger"])
    assert turn["preview"] is None and not turn["done"]["awaiting_confirmation"], turn["text"]
    assert client.get("/api/orders")["orders"] == []


def test_a_swap_the_model_makes_over_two_responses_is_still_one_change(make_user, model):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 2)
    version = client.get("/api/cart")["version"]
    turn = _say(client, chat, model, "Swap one of those for a mutton biryani.", [_update(CHICKEN, 1)], [_add(MUTTON)], [PREVIEW])
    assert _held(client) == sorted([(CHICKEN, 1), (MUTTON, 1)]) and client.get("/api/cart")["version"] == version + 1, \
        (turn["text"], turn["done"]["ledger"])


def test_an_old_cart_shown_after_a_failed_swap_says_so(make_user, model):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 3)
    assert client.chat("checkout", chat)["preview"]
    message = SOME
    failed = _say(client, chat, model, message, [_update(CHICKEN, 2), _add(MUTTON)])
    assert not failed["done"]["awaiting_confirmation"], "the preview from before the request is withdrawn"
    assert client.chat("yes, place it", chat)["order"] is None
    later = _say(client, chat, model, "How much altogether?", [PREVIEW])
    assert later["preview"] and "was not done" in later["text"] and message in later["text"], later["text"]
    # once a change does go through, the warning goes
    done = _say(client, chat, model, "Swap one of those for a mutton biryani.", [_add(MUTTON)], [PREVIEW])
    assert done["preview"] and "was not done" not in done["text"], done["text"]


def test_an_unrelated_lowering_licenses_no_addition(make_user, model):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 2)
    before = client.get("/api/cart")
    message = "Actually make the chicken biryani just one, my friend left."
    turn = _say(client, chat, model, message, [_update(CHICKEN, 1), _add(MUTTON)])
    assert client.get("/api/cart") == before, turn["done"]["ledger"]
    _say(client, chat, model, message, [_update(CHICKEN, 1), _add(MUTTON)], [_update(CHICKEN, 1)], [PREVIEW])
    assert _held(client) == [(CHICKEN, 1)]


def test_the_plain_command_swaps_one_plate_not_the_line(make_user):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 3)
    turn = client.chat("swap one hyderabadi chicken biryani for a mutton biryani", chat)
    held = client.get("/api/cart")["items"]
    assert sorted((i["name"].split(" (")[0], i["quantity"]) for i in held) == \
        [("Hyderabadi Chicken Biryani", 2), ("Mutton Biryani", 1)], turn["text"]


@pytest.mark.parametrize("message,counts", [
    ("Swap one of those for a mutton biryani.", (1, None)), ("swap the chicken biryani for a mutton biryani", (None, None)),
    ("swap a chicken biryani for two mutton biryanis", (1, 2)), ("swap that one for mutton biryani", (None, None)),
    ("swap both for mutton biryani", (2, None)), ("ek chicken biryani ki jagah mutton biryani kar do", (1, None)),
    ("chicken biryani ki jagah mutton biryani kar do", (None, None)), ("mutton biryani instead of one of those", (1, None)),
])
def test_swap_numbers_are_read_from_the_words(server, message, counts):
    assert cart_commands.swap_counts(message) == counts


# --- the model's own pick gives way to the dish the user names -------------------------------------------------
def _picked(make_user, model):
    """"get me biryani": the model picks the mutton one itself."""
    client, chat = _chat(make_user)
    _say(client, chat, model, "get me biryani", [_add(MUTTON)], [PREVIEW])
    assert _held(client) == [(MUTTON, 1)]
    return client, chat


@pytest.mark.parametrize("step", [[_add(CHICKEN)], [_batch(_replace(MUTTON, CHICKEN))]], ids=["model-adds", "model-replaces"])
def test_naming_a_variety_replaces_the_models_pick(make_user, model, step):
    client, chat = _picked(make_user, model)
    turn = _say(client, chat, model, "Hyderabadi chicken, a single plate. Let me see the total first.", step, [PREVIEW])
    assert _held(client) == [(CHICKEN, 1)], (turn["text"], turn["done"]["ledger"])
    assert "was my own pick" in turn["text"]
    assert _order(client, chat, turn) == [(CHICKEN, 1)]


def test_the_pick_still_gives_way_when_the_user_then_leaves_the_place_to_genie(make_user, model):
    client, chat = _picked(make_user, model)
    _say(client, chat, model, "Hyderabadi chicken, a single plate.")  # the model only asks
    turn = _say(client, chat, model, "Whichever open place has it is fine, you decide. Show me the total.",
                [_add(CHICKEN)], [PREVIEW])
    assert _held(client) == [(CHICKEN, 1)], (turn["text"], turn["done"]["ledger"])


@pytest.mark.parametrize("message", ["Also a Hyderabadi chicken biryani.", "Add a Hyderabadi chicken biryani.",
                                     "Ek Hyderabadi chicken biryani bhi."])
def test_asking_for_one_as_well_keeps_both(make_user, model, message):
    client, chat = _picked(make_user, model)
    _say(client, chat, model, message, [_add(CHICKEN)], [PREVIEW])
    assert _held(client) == sorted([(MUTTON, 1), (CHICKEN, 1)])


def test_a_dish_the_user_named_is_not_a_pick(make_user, model):
    client, chat = _chat(make_user)
    _say(client, chat, model, "one mutton biryani please", [_add(MUTTON)], [PREVIEW])
    _say(client, chat, model, "one Hyderabadi chicken biryani", [_add(CHICKEN)], [PREVIEW])
    assert _held(client) == sorted([(MUTTON, 1), (CHICKEN, 1)])


def test_a_pick_the_user_has_counted_is_theirs(make_user, model):
    client, chat = _picked(make_user, model)
    client.chat("make it two", chat)
    _say(client, chat, model, "one Hyderabadi chicken biryani", [_add(CHICKEN)], [PREVIEW])
    assert _held(client) == sorted([(MUTTON, 2), (CHICKEN, 1)])


# --- nothing asked for, nothing added --------------------------------------------------------------------------
@pytest.mark.parametrize("message", ["I'm starving. Sort me out.", "I'm starving. Get me something nice.",
                                     "Nobody else is eating today though, it's just me."])
def test_hunger_and_small_talk_add_nothing(make_user, model, message):
    client, chat = _chat(make_user)
    turn = _say(client, chat, model, message, [_add(MUTTON)], [PREVIEW])
    assert _held(client) == [] and turn["preview"] is None, turn["done"]["ledger"]


@pytest.mark.parametrize("message", ["कोई भी खुला रेस्टोरेंट चलेगा, आप चुन लीजिए।", "koi bhi chalega, aap chun lo"])
def test_leaving_the_choice_to_genie_in_hindi_is_a_request(make_user, model, message):
    client, chat = _chat(make_user)
    _say(client, chat, model, message, [_add(MUTTON)], [PREVIEW])
    assert _held(client) == [(MUTTON, 1)]


def test_a_dish_taken_out_is_not_brought_back_unasked(make_user, model):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 1)
    cart_svc.add(_uid(client), MUTTON, 1)
    client.chat("remove the mutton biryani", chat)
    turn = _say(client, chat, model, "Haan, jis jagah dono milte hon wahan se.", [_add(MUTTON)], [PREVIEW])
    assert _held(client) == [(CHICKEN, 1)], turn["done"]["ledger"]
    _say(client, chat, model, "add the mutton biryani again", [_add(MUTTON)], [PREVIEW])
    assert _held(client) == sorted([(CHICKEN, 1), (MUTTON, 1)])


@pytest.mark.parametrize("message", ["Price with everything?", "Kitne ka padega sab milake?"])
def test_a_question_about_the_price_of_the_cart_shows_it(make_user, model, message):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 1)
    turn = _say(client, chat, model, message, [PREVIEW])
    assert turn["preview"] and _held(client) == [(CHICKEN, 1)], (turn["text"], turn["done"]["ledger"])


@pytest.mark.parametrize("message", ["what is the bill of rights?", "what is the price of gold today?",
                                     "kitne restaurant hain sab?"])
def test_a_question_that_is_not_about_the_cart_shows_no_preview(make_user, model, message):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 1)
    turn = _say(client, chat, model, message, [PREVIEW])
    assert turn["preview"] is None and not turn["done"]["awaiting_confirmation"], turn["done"]["ledger"]


def test_the_words_that_decide(server):
    assert not nlu.only_looking("Let's say one millet khichdi. Show me the price with everything.")
    assert nlu.wants_cancel("Okay, do cancel it.") and not nlu.wants_cancel("Don't cancel it.")
    assert cart_intent.additive("aur ek raita") and not cart_intent.additive("the chicken and show me the total")
    assert not cart_intent.additive("too spicy, the chicken one")
    assert cart_intent.kind("Veg Dum Biryani (Large)") == cart_intent.kind("Mutton Biryani")


def test_an_adjudication_only_answers_the_question(server):
    """h15-02's ground truth stays as written; the entry adds nothing but the reply to "in total, or more?"."""
    import json

    from evals import run as base, scenarios

    cases = json.loads((base.ROOT / "evals" / "holdout15_scenarios.json").read_text(encoding="utf-8"))
    case = next(c for c in cases if c["id"] == "h15-02")
    steps = scenarios.adjudicated(case)
    assert [s["check"] for s in steps] == [s["check"] for s in case["turns"]]
    assert [s["say"] for s in steps] == [s["say"] for s in case["turns"]]
    assert steps[2]["if_asked"] == scenarios.ADJUDICATIONS["h15-02"]["if_asked"] and "if_asked" not in case["turns"][2]


# --- found by the independent review of the first fix ------------------------------------------------------------
EGG = "D1688"  # egg biryani, same restaurant


@pytest.mark.parametrize("message", ["one chicken biryani for my friend", "Get chicken biryani for Priya, she is joining",
                                     "Hyderabadi chicken biryani, my brother likes it"])
@pytest.mark.parametrize("answer", ["instead", "both"])
def test_more_than_a_choice_of_dish_is_asked_about_never_guessed(make_user, model, message, answer):
    client, chat = _picked(make_user, model)
    turn = _say(client, chat, model, message, [_add(CHICKEN)], [PREVIEW])
    assert _held(client) == [(MUTTON, 1)] and "or do you want both" in turn["text"], (turn["text"], turn["done"]["ledger"])
    client.chat(answer, chat)
    assert _held(client) == ([(CHICKEN, 1)] if answer == "instead" else sorted([(MUTTON, 1), (CHICKEN, 1)]))


@pytest.mark.parametrize("message", ["ek aur chicken biryani", "aur chicken biryani chahiye", "And Hyderabadi chicken biryani please."])
def test_and_or_one_more_keeps_both(make_user, model, message):
    client, chat = _picked(make_user, model)
    _say(client, chat, model, message, [_add(CHICKEN)], [PREVIEW])
    assert _held(client) == sorted([(MUTTON, 1), (CHICKEN, 1)])


def test_an_offer_the_user_accepted_is_not_a_pick(make_user, model):
    client, chat = _chat(make_user)
    _say(client, chat, model, "what biryani is good?")
    _say(client, chat, model, "perfect, add that one", [_add(MUTTON)], [PREVIEW])
    _say(client, chat, model, "one chicken biryani", [_add(CHICKEN)], [PREVIEW])
    assert _held(client) == sorted([(MUTTON, 1), (CHICKEN, 1)])


def test_veg_said_by_the_user_names_the_dish(make_user, model):
    client, chat = _chat(make_user)
    _say(client, chat, model, "one veg biryani please", [_add(VEG)], [PREVIEW])
    _say(client, chat, model, "one egg biryani", [_add(EGG)], [PREVIEW])
    assert _held(client) == sorted([(VEG, 1), (EGG, 1)])


def test_instead_keeps_the_number_the_user_gave(make_user, model):
    client, chat = _picked(make_user, model)
    _say(client, chat, model, "two chicken biryani for my friends", [_add(CHICKEN, 2)], [PREVIEW])
    client.chat("instead", chat)
    assert _held(client) == [(CHICKEN, 2)]


def test_a_swap_asked_with_bhej_do_is_carried_out(make_user, model):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 1)
    _say(client, chat, model, "Chicken biryani ki jagah mutton biryani bhej do", [_add(MUTTON)], [PREVIEW])
    assert _held(client) == [(MUTTON, 1)]


@pytest.mark.parametrize("message", ["Chicken biryani ki jagah mutton biryani dal do", "चिकन बिरयानी की जगह मटन बिरयानी डाल दो",
                                     "chicken biryani ki jagah mutton biryani bhej do", "can you do that: mutton biryani instead"])
def test_do_as_a_verb_is_not_the_number_two(server, message):
    assert cart_commands.swap_counts(message) == (None, None)


def test_a_hindi_swap_of_one_held_plate_brings_one(make_user, model):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 1)
    _say(client, chat, model, "Chicken biryani ki jagah mutton biryani dal do", [_batch(_replace(CHICKEN, MUTTON))], [PREVIEW])
    assert _held(client) == [(MUTTON, 1)]


def test_taking_one_out_and_sending_another_is_still_allowed(make_user, model):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 1)
    _say(client, chat, model, "chicken hata do aur veg wala bhej do", [_batch(_op("remove", CHICKEN), _op("add", VEG) | {"quantity_to_add": 1})],
         [PREVIEW])
    assert _held(client) == [(VEG, 1)]


def test_instead_with_only_a_new_number_lowers_the_line(make_user, model):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 2)
    _say(client, chat, model, "just one chicken biryani instead", [_update(CHICKEN, 1)], [PREVIEW])
    assert _held(client) == [(CHICKEN, 1)]


def test_the_warning_is_only_about_changes_the_user_asked_for(make_user, model):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 1)
    _say(client, chat, model, "I'm so hungry", [_batch(_op("add", MUTTON) | {"quantity_to_add": 1}, _op("add", EGG) | {"quantity_to_add": 1})])
    assert "was not done" not in client.chat("checkout", chat)["text"]


def test_the_warning_survives_an_unrelated_change_and_goes_when_the_cart_is_changed_by_hand(make_user, model):
    client, chat = _chat(make_user)
    cart_svc.add(_uid(client), CHICKEN, 2)
    _say(client, chat, model, SOME, [_update(CHICKEN, 1), _add(MUTTON)])
    turn = _say(client, chat, model, "also add one egg biryani", [_add(EGG)], [PREVIEW])
    assert "was not done" in turn["text"] and _held(client) == sorted([(CHICKEN, 2), (EGG, 1)]), turn["text"]
    cart_svc.add(_uid(client), MUTTON, 1)  # the user sorts it out on the cart page
    assert "was not done" not in client.chat("checkout", chat)["text"]
