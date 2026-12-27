"""The state machine end to end: a scripted interpretation, then the real transition, the saved claim, the real MCP
endpoint and the database. Every case reads the rows afterwards."""
from __future__ import annotations

import asyncio
import json
import time
import uuid

import pytest

from app import db
from app.genie import agent, fsm, fsm_store, orchestrator, shadow
from app.genie import tools as mcp_tools
from app.genie.intent_frame import IntentFrame
from helpers import DISHES, call, dish
from test_stage0_final import _uid

pytestmark = pytest.mark.usefixtures("server")


def _rows(sql, *args):
    with db.read() as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def _held(user):
    return {r["dish_id"]: r["quantity"] for r in _rows("SELECT dish_id, quantity FROM cart_items WHERE user_id = ?", user["id"])}


def _orders(user):
    return _rows("SELECT id, status FROM orders WHERE user_id = ?", user["id"])


def _effects(convo):
    return [(r["effect_type"], r["status"]) for r in _rows("SELECT * FROM fsm_effects WHERE conversation_id = ? ORDER BY created_at", convo)]


@pytest.fixture
def two():
    """Two dishes of one open restaurant, each the only one on its menu with exactly that name."""
    found = {d["id"]: d for d in DISHES}
    return found["D1203"], found["D1205"]  # Chole Bhature, Kadai Paneer: 184 each


class Chat:
    def __init__(self, client):
        self.client, self.user, self.id = client, _uid(client), uuid.uuid4().hex

    def say(self, message, event_id=None, before=None, **frame):
        """One turn. `frame` is what the model made of it; without one the code must read the words itself."""
        async def main():
            state, version = agent.load_state_with_version(self.user["id"], self.id)
            machine = fsm_store.deserialize_state(state.get("fsm"))
            read = IntentFrame(**{"confidence": 0.95, **frame}) if frame else \
                orchestrator.frame_from_words(message, machine, [tuple(i) for i in state.get("preview_items") or []])
            assert read is not None, message
            events = []

            async def emit(e):
                events.append(e)

            async with mcp_tools.connect(self.user["id"], state, emit, message, self.id) as tools:
                if before:
                    before(tools)
                turn = await orchestrator.handle(tools, self.user, self.id, event_id or uuid.uuid4().hex, message, read, version)
                turn.calls = [e["name"] for e in tools.ledger]
                return turn
        return asyncio.run(main())

    @property
    def machine(self):
        return fsm_store.load_fsm_state(self.user["id"], self.id, auto_recover=False)[0]


@pytest.fixture
def chat(make_user):
    return Chat(make_user(budget=5000))


def _fill(chat, food, quantity):
    assert call(chat.client, "add_to_cart", dish_id=food["id"], quantity=quantity)["ok"]


def _edit(*ops, **kw):
    return {"intent": "cart_edit", "cart_operations": list(ops), **kw}


# --- edits -------------------------------------------------------------------------------------------------------
def test_removing_one_of_four_leaves_three(chat, two):
    _fill(chat, two[0], 4)
    turn = chat.say(f"Remove one {two[0]['name']}", **_edit({"action": "remove", "item_name": two[0]["name"], "quantity": 1}))
    assert turn.accepted and _held(chat.user) == {two[0]["id"]: 3} and "3 × " in turn.reply
    assert _effects(chat.id) == [("apply_cart_changes", "completed")]


def test_a_change_beside_a_yes_that_was_not_made_is_owned_up_to(chat, two):
    _fill(chat, two[0], 3)
    chat.say("show my order", intent="preview_order")
    turn = chat.say("Yes, but make it two", intent="confirm_order")
    assert "have not made the change" in turn.reply and "3 × " in turn.reply and _held(chat.user) == {two[0]["id"]: 3}


def test_a_dish_is_found_by_name_before_any_restaurant_is_chosen(chat, two):
    """Found by a live run: with an empty cart every "add X" ended in "could not find X"."""
    found = chat.say("Find Chole Bhature", intent="search_restaurants", search_query="Chole Bhature")
    assert "Chole Bhature" in found.reply and _held(chat.user) == {}
    add = _edit({"action": "add", "item_name": "Chole Bhature", "quantity": 4})
    asked = chat.say("Add four Chole Bhature", **add)
    assert "Which one?" in asked.reply and "Chaat House 49" in asked.reply and _held(chat.user) == {}
    done = chat.say("Add four Chole Bhature from Chaat House 49", **add)
    assert _held(chat.user) == {two[0]["id"]: 4}, done.reply


def test_a_dish_nobody_sells_is_said_to_be_missing(chat):
    turn = chat.say("Add two moon cheese", **_edit({"action": "add", "item_name": "moon cheese", "quantity": 2}))
    assert "could not find" in turn.reply and _held(chat.user) == {}


def test_a_search_for_a_taste_is_not_a_search_for_a_name(chat):
    turn = chat.say("Find something spicy", intent="search_restaurants", search_query="something spicy")
    assert "₹" in turn.reply


def test_several_changes_are_one_write(chat, two):
    a, b = two
    _fill(chat, a, 2)
    turn = chat.say(f"Add three {b['name']} and remove the {a['name']}",
                    **_edit({"action": "add", "item_name": b["name"], "quantity": 3}, {"action": "remove", "item_name": a["name"]}))
    assert _held(chat.user) == {b["id"]: 3} and turn.calls.count("apply_cart_changes") == 1
    keys = _rows("SELECT operation, status FROM idempotency_records WHERE actor_id = ?", chat.user["id"])
    assert keys == [{"operation": "apply_cart_changes", "status": "succeeded"}]


def test_replacement_keeps_the_count_and_a_no_op_changes_nothing(chat, two):
    a, b = two
    _fill(chat, a, 2)
    chat.say(f"Replace the {a['name']} with {b['name']}",
             **_edit({"action": "replace", "item_name": a["name"], "replacement_item_name": b["name"]}))
    assert _held(chat.user) == {b["id"]: 2}
    turn = chat.say(f"Replace the {b['name']} with {b['name']}",
                    **_edit({"action": "replace", "item_name": b["name"], "replacement_item_name": b["name"]}))
    assert "Nothing was changed" in turn.reply and _held(chat.user) == {b["id"]: 2} and len(_effects(chat.id)) == 1


def test_a_model_may_not_put_in_what_the_user_did_not_say(chat, two):
    a, b = two
    _fill(chat, a, 1)
    for frame in (_edit({"action": "add", "item_name": b["name"], "quantity": 1}),           # another dish
                  _edit({"action": "set", "item_name": a["name"], "quantity": 7}),           # another number
                  _edit({"action": "add", "dish_id": b["id"], "quantity": 2}),               # an id, unnamed
                  _edit({"action": "clear"})):                                              # another change
        turn = chat.say(f"Add two {a['name']}", **frame)
        assert turn.event == "CLARIFICATION_NEEDED" and "not changed anything" in turn.reply
    assert _held(chat.user) == {a["id"]: 1} and _effects(chat.id) == []


NOT_INSTRUCTIONS = [
    ("How do I cancel an order?", "cancel_order"), ("Should I cancel my order?", "cancel_order"), ("Did you cancel my order?", "cancel_order"),
    ("I was going to cancel my order but keep it.", "cancel_order"), ("Stop asking me to cancel my order.", "cancel_order"),
    ("Cancel my order if it takes more than an hour.", "cancel_order"), ("kya main order cancel karun?", "cancel_order"),
    ("मेरा ऑर्डर कैंसल मत करो", "cancel_order"), ("क्या मैं ऑर्डर कैंसल करूं?", "cancel_order"),
    ("Should I clear my cart?", "clear"), ("The table is empty.", "clear"), ("Keep the cart, clear my doubt first.", "clear"),
    ("kya cart khali karun?", "clear"), ("कार्ट खाली मत करो", "clear"),
    ("Should I remove the {a}?", "remove"), ("Did you add two {a}?", "add"), ("I usually add two {a}.", "add"),
    ("Add two {a} if it is cheap", "add"), ("My friend said add two {a}", "add"), ("kya main do {a} add karun?", "add"),
    ("Main hamesha do {a} add karta hoon", "add"),
]


@pytest.mark.parametrize("message,meant", NOT_INSTRUCTIONS)
def test_words_that_are_not_an_instruction_change_nothing(chat, two, message, meant):
    a = two[0]
    _fill(chat, a, 1)
    order = call(chat.client, "place_order", confirmation_id=call(chat.client, "preview_order")["preview"]["confirmation_id"])["order"]["id"]
    _fill(chat, a, 1)
    _seed(chat, last_order_id=order)
    frame = {"cancel_order": {"intent": "cancel_order"}, "clear": _edit({"action": "clear"}),
             "remove": _edit({"action": "remove", "item_name": a["name"]}),
             "add": _edit({"action": "add", "item_name": a["name"], "quantity": 2})}[meant]
    turn = chat.say(message.format(a=a["name"]), **frame, )
    assert turn.event == "CLARIFICATION_NEEDED" and _held(chat.user) == {a["id"]: 1}
    assert [o["status"] == "CANCELLED" for o in _orders(chat.user)] == [False] and _effects(chat.id) == []


def _seed(chat, **fields):
    state, version = fsm_store.load_fsm_state(chat.user["id"], chat.id)
    fsm_store.save_fsm_state(chat.user["id"], chat.id, fsm.replace(state, **fields), expected_version=version,
                             keep={k: v for k, v in agent._new_state().items()})


@pytest.mark.parametrize("message", ["Cancel my order", "mera order cancel kar do", "मेरा ऑर्डर कैंसल कर दो"])
def test_a_plain_cancel_is_carried_out(chat, two, message):
    _fill(chat, two[0], 1)
    order = call(chat.client, "place_order", confirmation_id=call(chat.client, "preview_order")["preview"]["confirmation_id"])["order"]["id"]
    _seed(chat, last_order_id=order, phase="ORDER_COMPLETED")
    turn = chat.say(message)
    assert _orders(chat.user) == [{"id": order, "status": "CANCELLED"}] and "has been cancelled" in turn.reply


@pytest.mark.parametrize("message", ["Clear my cart", "cart khaali kar do", "मेरा कार्ट खाली करो"])
def test_a_plain_clear_is_carried_out(chat, two, message):
    _fill(chat, two[0], 2)
    assert chat.say(message).accepted and _held(chat.user) == {}


@pytest.mark.parametrize("message", ["Add two {a}", "do {a} add karo", "{a} do daal do", "please add 2 {a}"])
def test_a_plain_add_is_carried_out(chat, two, message):
    a = two[0]
    _fill(chat, a, 1)
    chat.say(message.format(a=a["name"]), **_edit({"action": "add", "item_name": a["name"], "quantity": 2}))
    assert _held(chat.user) == {a["id"]: 3}


# --- confirming ----------------------------------------------------------------------------------------------------
def _previewed(chat, food, quantity=1):
    _fill(chat, food, quantity)
    turn = chat.say("show my order")
    assert turn.awaiting and "Nothing is ordered yet" in turn.reply
    return chat.machine.pending_confirmation_id


def test_a_yes_places_the_preview_that_was_shown_once(chat, two):
    _previewed(chat, two[0])
    turn = chat.say("yes, place it", event_id="msg-1")
    assert "Order placed!" in turn.reply and len(_orders(chat.user)) == 1 and _effects(chat.id) == [("place_order", "completed")]
    again = chat.say("yes, place it", event_id="msg-1", intent="confirm_order")
    assert again.code == "DUPLICATE_EVENT" and len(_orders(chat.user)) == 1


@pytest.mark.parametrize("message", ["Yes and make it three.", "Add two {b} and place the order.", "Yes, remove the {a} and place the order",
                                     "haan aur ek {b} add karo"])
def test_a_yes_with_a_change_never_places_the_old_preview(chat, two, message):
    a, b = two
    _previewed(chat, a)
    turn = chat.say(message.format(a=a["name"], b=b["name"]), intent="confirm_order")
    assert not turn.awaiting and "withdrawn" in turn.reply
    chat.say("yes, place it", intent="confirm_order")
    assert _orders(chat.user) == [] and _held(chat.user) == {a["id"]: 1}


def test_a_preview_that_was_not_shown_cannot_be_confirmed(chat, two):
    _previewed(chat, two[0])
    orchestrator.withdraw_unseen_preview(chat.user["id"], chat.id)
    turn = chat.say("yes, place it", intent="confirm_order")
    assert turn.code == "UNVERIFIED_CONFIRMATION" and _orders(chat.user) == []


def test_a_large_order_is_asked_about_twice(chat):
    food = dish(veg_type="veg", allergens=[], price=lambda p: 200 <= p <= 400)
    _previewed(chat, food, 12)
    first = chat.say("yes, place it")
    assert "confirm once more" in first.reply and _orders(chat.user) == [] and first.awaiting
    assert "Order placed!" in chat.say("yes, place it").reply and len(_orders(chat.user)) == 1
    assert _effects(chat.id) == [("place_order", "continuation"), ("place_order", "completed")]


def test_a_cart_changed_by_hand_withdraws_the_yes(chat, two):
    _previewed(chat, two[0])
    _fill(chat, two[1], 1)
    assert chat.say("yes, place it", intent="confirm_order").code == "CART_CHANGED" and _orders(chat.user) == []


# --- restrictions and limits ----------------------------------------------------------------------------------------
def test_an_allergy_beats_the_yes_beside_it(chat, two):
    _previewed(chat, two[0])
    turn = chat.say("yes place it, I am allergic to peanuts", intent="confirm_order")
    assert not turn.awaiting and _orders(chat.user) == []
    assert "peanut" in agent.load_state(chat.user["id"], chat.id)["constraints"]["allergens"]


def test_an_allergy_only_the_model_heard_blocks_food_until_it_is_settled(chat, two):
    a = two[0]
    _fill(chat, a, 1)
    turn = chat.say("the usual trouble with kaju you know", intent="set_constraint", dietary_statements=[{"kind": "allergy", "value": "zorblax"}])
    assert chat.machine.has_unresolved_allergy and "could not tell which food" in turn.reply
    add = _edit({"action": "add", "item_name": a["name"], "quantity": 1})
    assert chat.say(f"Add one {a['name']}", **add).code == "UNRESOLVED_ALLERGY"
    chat.say("my brother has no allergies", intent="set_constraint", dietary_statements=[{"kind": "clear_provisional", "value": "x"}])
    assert chat.machine.has_unresolved_allergy
    chat.say("no allergy", intent="set_constraint", dietary_statements=[{"kind": "clear_provisional", "value": "x"}])
    assert not chat.machine.has_unresolved_allergy
    chat.say(f"Add one {a['name']}", **add)
    assert _held(chat.user) == {a["id"]: 2}


@pytest.mark.parametrize("message,kind,amount", [
    ("My friend's bill was 900", "set_limit", 900), ("I won't pay 900", "set_limit", 900), ("Is the dosa under 200?", "set_limit", 200),
    ("hello there", "set_limit", 500), ("The thali costs 300", "set_ceiling", 300)])
def test_a_figure_that_is_not_a_limit_sets_none(chat, message, kind, amount):
    chat.say(message, intent="set_constraint", budget={"kind": kind, "amount": amount})
    assert chat.machine.active_max_total is None and chat.machine.standing_max_total is None


def test_limits_for_one_order_and_for_every_order(chat, two):
    say = lambda m, kind, amount=None: chat.say(m, intent="set_constraint", budget={"kind": kind, "amount": amount})  # noqa: E731
    say("keep every order under 400", "set_ceiling", 400)
    say("keep this order under 300", "this_order_only", 300)
    assert (chat.machine.active_max_total, chat.machine.standing_max_total) == (300, 400)
    say("remove the limit for this order", "lift_limit")
    assert (chat.machine.active_max_total, chat.machine.standing_max_total) == (None, 400)
    _previewed(chat, two[0])
    chat.say("yes, place it")
    assert (chat.machine.active_max_total, chat.machine.standing_max_total) == (400, 400)
    say("raise my limit to 900", "change_limit", 900)
    assert chat.machine.standing_max_total == 900
    say("remove the limit", "lift_limit")
    assert (chat.machine.active_max_total, chat.machine.standing_max_total) == (None, None)


def test_the_limit_is_enforced_by_the_write_itself(chat, two):
    _fill(chat, two[0], 1)
    chat.say("keep it under 150", intent="set_constraint", budget={"kind": "set_limit", "amount": 150})
    turn = chat.say(f"Add nine {two[0]['name']}", **_edit({"action": "add", "item_name": two[0]["name"], "quantity": 9}))
    assert _held(chat.user) == {two[0]["id"]: 1} and "150" in turn.reply and _effects(chat.id) == [("apply_cart_changes", "failed")]


# --- crashes, lost answers and rivals ---------------------------------------------------------------------------------
def _expire(convo):
    with db.write() as conn:
        conn.execute("UPDATE fsm_effects SET lease_expires_at = 0 WHERE conversation_id = ?", (convo,))


class Died(BaseException):
    """The process is gone: nothing after it runs."""


def _die(monkeypatch, sent: bool):
    real = mcp_tools.Tools._request

    async def request(self, name, args):
        if name not in orchestrator.WRITES:
            return await real(self, name, args)
        if sent:
            await real(self, name, args)
        raise Died()

    monkeypatch.setattr(mcp_tools.Tools, "_request", request)


def _crash(chat, message, **frame):
    with pytest.raises(BaseException) as caught:
        chat.say(message, **frame)
    assert "Died" in repr(caught.value) or isinstance(caught.value, BaseExceptionGroup)


@pytest.mark.parametrize("sent", [False, True], ids=["before the commit", "after the commit"])
def test_a_worker_that_dies_while_ordering(chat, two, monkeypatch, sent):
    _previewed(chat, two[0])
    with monkeypatch.context() as m:
        _die(m, sent)
        _crash(chat, "yes, place it", event_id="msg-9")
    assert _effects(chat.id) == [("place_order", "pending")] and len(_orders(chat.user)) == int(sent)
    # its lease still runs: nobody else touches it, and nothing new starts
    held = chat.say("yes, place it", intent="confirm_order")
    assert held.code == "EFFECT_IN_FLIGHT" and len(_orders(chat.user)) == int(sent)
    _expire(chat.id)
    after = chat.say("yes, place it", event_id="msg-9", intent="confirm_order")
    assert after.code == "DUPLICATE_EVENT" and len(_orders(chat.user)) == int(sent)  # found out, not sent again
    assert ("did go through" if sent else "did not go through") in after.notice
    assert _effects(chat.id) == [("place_order", "completed" if sent else "failed")]
    assert chat.machine.phase == ("ORDER_COMPLETED" if sent else "ERROR_RECOVERY")


@pytest.mark.parametrize("sent", [False, True], ids=["before the commit", "after the commit"])
def test_a_worker_that_dies_while_editing(chat, two, monkeypatch, sent):
    a = two[0]
    _fill(chat, a, 1)
    edit = _edit({"action": "add", "item_name": a["name"], "quantity": 2})
    with monkeypatch.context() as m:
        _die(m, sent)
        _crash(chat, f"Add two {a['name']}", **edit)
    assert _held(chat.user) == {a["id"]: 3 if sent else 1}
    _expire(chat.id)
    after = chat.say(f"Add two {a['name']}", **edit)  # a new message: a new change, after the old one is settled
    assert _held(chat.user) == {a["id"]: 5 if sent else 3} and after.notice
    assert _effects(chat.id) == [("apply_cart_changes", "completed" if sent else "failed"), ("apply_cart_changes", "completed")]


def test_a_lost_answer_is_settled_within_the_turn(chat, two, monkeypatch):
    a = two[0]
    _fill(chat, a, 1)
    real = mcp_tools.Tools._request

    async def lost(self, name, args):
        result = await real(self, name, args)
        if name in orchestrator.WRITES:
            raise ConnectionError("the reply never arrived")
        return result

    with monkeypatch.context() as m:
        m.setattr(mcp_tools.Tools, "_request", lost)
        turn = chat.say(f"Add two {a['name']}", **_edit({"action": "add", "item_name": a["name"], "quantity": 2}))
    assert _held(chat.user) == {a["id"]: 3} and "Cart updated" in turn.reply and _effects(chat.id) == [("apply_cart_changes", "completed")]


def test_an_effect_nobody_can_settle_stays_unknown(chat, two):
    """Its retry record is gone and the cart has moved on: the ledger keeps "unknown" and the user is asked to look."""
    a = two[0]
    _fill(chat, a, 1)
    effect = fsm.PendingEffect("eff_old", "old", "apply_cart_changes", (), expected_cart_version=0)
    _seed(chat, pending_effect=effect, in_flight_event_id="old", phase="EDITING_CART")
    with db.write() as conn:
        conn.execute("UPDATE fsm_effects SET created_at = 1, lease_expires_at = 0 WHERE conversation_id = ?", (chat.id,))
    turn = chat.say("Clear my cart")
    assert "could not find out" in turn.notice and _held(chat.user) == {}
    assert sorted(_effects(chat.id)) == [("apply_cart_changes", "completed"), ("apply_cart_changes", "unknown")]


def test_of_two_workers_one_writes(chat, two):
    a = two[0]
    _fill(chat, a, 1)
    frame = IntentFrame(confidence=0.95, **_edit({"action": "add", "item_name": a["name"], "quantity": 2}))

    async def one():
        state, version = agent.load_state_with_version(chat.user["id"], chat.id)

        async def emit(_):
            pass
        async with mcp_tools.connect(chat.user["id"], state, emit, f"Add two {a['name']}", chat.id) as tools:
            await barrier.wait()
            turn = await orchestrator.handle(tools, chat.user, chat.id, uuid.uuid4().hex, f"Add two {a['name']}", frame, version)
            return turn, [e["name"] for e in tools.ledger if e["name"] in orchestrator.WRITES]

    async def race():
        global barrier
        barrier = asyncio.Barrier(4)
        return await asyncio.gather(*(one() for _ in range(4)))

    turns = asyncio.run(race())
    assert _held(chat.user) == {a["id"]: 3} and sum(len(writes) for _, writes in turns) == 1
    assert all("Nothing was done by this" in t.reply for t, writes in turns if not writes)


def test_an_event_is_remembered_after_its_state_has_forgotten_it(chat, two):
    a = two[0]
    _fill(chat, a, 1)
    edit = _edit({"action": "add", "item_name": a["name"], "quantity": 1})
    chat.say(f"Add one {a['name']}", event_id="the-first", **edit)
    for _ in range(fsm.MAX_PROCESSED_EVENTS + 3):
        state, version = fsm_store.load_fsm_state(chat.user["id"], chat.id)
        moved = fsm.transition(state, fsm.make_event(uuid.uuid4().hex, "QUESTION_ASKED"), fsm.TransitionContext(now=time.time()))
        fsm_store.save_fsm_state(chat.user["id"], chat.id, moved.state, expected_version=version)
    assert "the-first" not in chat.machine.processed_event_ids
    assert chat.say(f"Add one {a['name']}", event_id="the-first", **edit).code == "DUPLICATE_EVENT" and _held(chat.user) == {a["id"]: 2}


def test_two_chats_may_use_the_same_message_id(make_user, two):
    a = two[0]
    for chat in (Chat(make_user()), Chat(make_user())):
        _fill(chat, a, 1)
        chat.say(f"Add one {a['name']}", event_id="same", **_edit({"action": "add", "item_name": a["name"], "quantity": 1}))
        assert _held(chat.user) == {a["id"]: 2}


def test_a_settled_effect_is_never_opened_again(chat, two):
    _previewed(chat, two[0])
    chat.say("yes, place it")
    state, version = fsm_store.load_fsm_state(chat.user["id"], chat.id)
    with pytest.raises(fsm_store.DuplicateEffectEventError):
        fsm_store.save_fsm_state(chat.user["id"], chat.id, fsm.replace(state, pending_effect=fsm.replace(state.pending_effect, status="pending")),
                                 expected_version=version)
    assert _effects(chat.id) == [("place_order", "completed")]


# --- through the web endpoint -----------------------------------------------------------------------------------------
def test_the_page_talks_to_it_only_when_switched_on(make_user, two, monkeypatch):
    a = two[0]
    client = make_user(budget=5000)
    call(client, "add_to_cart", dish_id=a["id"], quantity=2)
    monkeypatch.setenv("GENIE_FSM_ENABLED", "1")

    async def read(config, message, **_):
        return shadow.ShadowExtraction(IntentFrame(**_edit({"action": "remove", "item_name": a["name"], "quantity": 1}, confidence=0.9)), ok=True)

    monkeypatch.setattr(shadow, "extract_intent", read)
    monkeypatch.setattr(agent, "planner_name", lambda config=None: "llm")
    convo = uuid.uuid4().hex
    turn = client.chat(f"Remove one {a['name']}", convo)
    assert turn["done"]["fsm"]["event"] == "CART_EDIT_REQUESTED" and _held(_uid(client)) == {a["id"]: 1}
    assert client.chat("show my order", convo)["done"]["awaiting_confirmation"]
    placed = client.chat("yes, place it", convo)
    assert placed["order"] and [x["type"] for x in placed["done"]["actions"]] == ["order_placed"]
    monkeypatch.setenv("GENIE_FSM_ENABLED", "0")
    assert "fsm" not in client.chat("show my cart", uuid.uuid4().hex)["done"]


def test_without_a_model_nothing_is_guessed(make_user, two, monkeypatch):
    client = make_user()
    call(client, "add_to_cart", dish_id=two[0]["id"], quantity=1)
    monkeypatch.setenv("GENIE_FSM_ENABLED", "1")
    turn = client.chat("something nice for tonight", uuid.uuid4().hex)
    assert turn["done"]["planner"] == "unavailable" and _held(_uid(client)) == {two[0]["id"]: 1}
    assert json.dumps(turn["done"]["actions"]) == "[]"
