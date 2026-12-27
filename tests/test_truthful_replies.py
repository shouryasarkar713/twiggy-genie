"""What a reply says was done comes from the record, whatever the model writes. Each case drives the whole chat path with
a scripted model and checks the cart in the database as well as the words."""
from __future__ import annotations

import pytest

from app.genie import outcomes
from test_cart_correctness import CHICKEN, MUTTON, VEG, _chat, _held
from test_cart_correctness import _say as _say_steps
from test_llm_planner import model  # noqa: F401
from test_stage0_final import PREVIEW, _add, _batch, _op, _update

ADDED = "I've added the mutton biryani to your cart!"


def _say(client, chat, model, message, *calls):
    return _say_steps(client, chat, model, message, *([c] for c in calls))


def _start(make_user, model, plates=1):
    client, chat = _chat(make_user)
    _say(client, chat, model, f"Add {plates} chicken biryani", _add(CHICKEN, plates), PREVIEW)
    assert _held(client) == [(CHICKEN, plates)]
    return client, chat


def _final(client, chat, model, message, *steps, says):
    model.script = [*([c] for c in steps), says]
    return client.chat(message, chat)


def test_a_swap_that_was_only_discussed_is_reported_as_not_made(make_user, model):
    """h16-08: the model asked which dish instead of swapping, twice, and the next bill showed the old dish without a word."""
    client, chat = _start(make_user, model)
    turn = _final(client, chat, model, "Hmm, that is going to be too fiery for me. Swap it for a plain mutton biryani instead.", says="Regular or large?")
    assert "Regular or large?" in turn["text"] and "I have not made that change." in turn["text"]
    assert "Your cart still has 1 × " in turn["text"] and _held(client) == [(CHICKEN, 1)]
    bill = _final(client, chat, model, "Bill please, no ordering yet.", ("view_cart", {}), PREVIEW, says="Here is your bill.")
    assert 'what you asked for with "Hmm, that is going to be too fiery for me. Swap it for a plain mutton biryani instead." was not done' in bill["text"]
    done = _say(client, chat, model, "Swap the chicken biryani for the mutton biryani", _batch({"action": "replace", "dish_id": CHICKEN, "new_dish_id": MUTTON}))
    assert _held(client) == [(MUTTON, 1)] and "was not done" not in done["text"] and done["preview"]


def test_an_add_the_model_only_claims_is_denied(make_user, model):
    client, chat = _start(make_user, model)
    turn = _final(client, chat, model, "Add a mutton biryani too", says=ADDED)
    assert "added the mutton" not in turn["text"] and "I have not made that change." in turn["text"]
    assert _held(client) == [(CHICKEN, 1)]


def test_a_claim_nobody_asked_for_is_followed_by_the_facts(make_user, model):
    client, chat = _start(make_user, model)
    turn = _final(client, chat, model, "Thanks, that is kind of you", says="It is all updated and added.")
    assert "Nothing was changed by this message." in turn["text"] and _held(client) == [(CHICKEN, 1)]


def test_an_open_question_is_settled_by_the_answer(make_user, model):
    client, chat = _start(make_user, model)
    _final(client, chat, model, "Add a mutton biryani too", says="Regular or large?")
    done = _say(client, chat, model, "Add one mutton biryani, regular", _add(MUTTON), PREVIEW)
    assert _held(client) == [(MUTTON, 1), (CHICKEN, 1)] and "was not done" not in done["text"]


def test_a_refused_change_leaves_only_the_record_and_the_models_question(make_user, model):
    """h18-26: "I added X... Your cart now has both" stood above "I did not change anything"."""
    client, chat = _start(make_user, model)
    turn = _final(client, chat, model, "Also add a mutton biryani", _batch(_op("add", MUTTON) | {"quantity_to_add": 9}),
                  says="I added 9 mutton biryanis. Your cart now has both. How many would you like?")
    assert "Your cart now has both" not in turn["text"] and "I added" not in turn["text"]
    assert "How many would you like?" in turn["text"] and "I did not change anything" in turn["text"]
    assert "Your cart still has 1 × " in turn["text"] and _held(client) == [(CHICKEN, 1)] and not turn["preview"]
    assert [o["status"] for o in turn["done"]["outcome"]["operations"]] == ["rejected"]


@pytest.mark.parametrize("steps", [
    [_add(MUTTON), _update(CHICKEN, 0)],
    [_batch(_op("add", MUTTON) | {"quantity_to_add": 1}, _op("remove", CHICKEN))],
], ids=["add-then-remove", "one-batch"])
def test_instead_of_a_refused_dish_keeps_what_was_in_the_cart(make_user, model, steps):
    """h18-26: the salad was refused, so "sprouts chaat instead" stands for the salad; the khichdi stays."""
    client, chat = _chat(make_user, allergens=["dairy"])
    _say(client, chat, model, "Add 1 chicken biryani", _add(CHICKEN), PREVIEW)
    refused = client.chat("Also a paneer tikka.", chat)
    assert "can't order" in refused["text"], refused["text"]
    turn = _say(client, chat, model, "Right, silly me. Mutton biryani instead.", *steps)
    assert _held(client) == [(MUTTON, 1), (CHICKEN, 1)] and turn["preview"]


def test_a_successful_batch_shows_the_saved_cart(make_user, model):
    client, chat = _start(make_user, model)
    turn = _final(client, chat, model, "Make the chicken biryani two and add one mutton biryani",
                  _batch(_op("set_total", CHICKEN) | {"total_quantity": 2}, _op("add", MUTTON) | {"quantity_to_add": 1}), says="I removed everything.")
    shown = sorted((i["dish_id"], i["quantity"]) for i in turn["preview"]["cart"]["items"])
    assert shown == _held(client) == [(MUTTON, 1), (CHICKEN, 2)] and "removed everything" not in turn["text"]
    outcome = turn["done"]["outcome"]
    assert outcome["changed"] and outcome["cart_after"] == {CHICKEN: 2, MUTTON: 1} and not outcome["unfulfilled"]


def test_a_batch_with_one_unsafe_part_changes_nothing_and_says_so(make_user, model):
    client, chat = _chat(make_user, allergens=["tree_nuts"])
    _say(client, chat, model, "Add 1 chicken biryani", _add(CHICKEN), PREVIEW)
    turn = _final(client, chat, model, "Add one mutton biryani and one veg biryani",
                  _batch(_op("add", MUTTON) | {"quantity_to_add": 1}, _op("add", VEG) | {"quantity_to_add": 1}), says="Both are in the cart now.")
    assert _held(client) == [(CHICKEN, 1)] and "Both are in" not in turn["text"] and not turn["preview"], (turn["text"][-700:], turn["done"]["planner"], [(e["name"], e["ok"], e["code"], e["args"]) for e in turn["done"]["ledger"]])
    assert "still has 1 × " in turn["text"] and turn["done"]["outcome"]["unfulfilled"]


def test_a_removal_that_was_never_sent_is_not_claimed(make_user, model):
    client, chat = _start(make_user, model, 2)
    turn = _final(client, chat, model, "Remove one chicken biryani please", says="Done, it is removed.")
    held = _held(client)
    assert ("I have not made that change." in turn["text"]) == (held == [(CHICKEN, 2)])  # code may carry it out itself
    if held == [(CHICKEN, 1)]:
        assert turn["preview"]["cart"]["items"][0]["quantity"] == 1


@pytest.mark.parametrize("name,words", [("place_order", "whether your order was placed"), ("cancel_order", "whether your order was cancelled"),
                                        ("apply_cart_changes", "whether your cart was changed")])
def test_an_unknown_outcome_is_never_a_yes_or_a_no(name, words):
    entry = {"name": name, "args": {}, "ok": False, "code": "UNKNOWN_OUTCOME"}
    turn = outcomes.collect([entry], {}, {}, [])
    text = outcomes.unknown_text(turn, {"items": [], "total": 0})
    assert turn.any("unknown") and words in text and "check" in text and "did not" not in text and "unchanged" not in text


def test_a_dry_run_is_not_an_operation():
    ledger = [{"name": "apply_cart_changes", "args": {"dry_run": True}, "ok": True, "code": None}]
    assert outcomes.collect(ledger, {}, {}, []).operations == []


def test_a_lost_reply_after_the_commit_is_reported_as_done(make_user, model, monkeypatch):
    import httpx

    from app.genie import tools as mcp_tools
    client, chat = _start(make_user, model)
    real, lost = mcp_tools.Tools._request, []

    async def once_lost(self, name, args):
        result = await real(self, name, args)
        if mcp_tools.writes(name, args) and not lost:
            lost.append(name)
            raise httpx.ReadTimeout("lost")
        return result

    monkeypatch.setattr(mcp_tools.Tools, "_request", once_lost)
    turn = _say(client, chat, model, "Add one mutton biryani too", _add(MUTTON), PREVIEW)
    assert lost and _held(client) == [(MUTTON, 1), (CHICKEN, 1)] and turn["preview"]


def test_an_outcome_nobody_can_settle_is_said_to_be_uncertain(make_user, model, monkeypatch):
    import httpx

    from app.genie import tools as mcp_tools
    from app.services import idempotency
    client, chat = _start(make_user, model)
    real = mcp_tools.Tools._request

    async def lost(self, name, args):
        result = await real(self, name, args)
        if mcp_tools.writes(name, args):
            raise httpx.ReadTimeout("lost")
        return result

    def broken(*_):
        raise OSError("disk")

    monkeypatch.setattr(mcp_tools.Tools, "_request", lost)
    monkeypatch.setattr(idempotency, "settle", broken)
    turn = _say(client, chat, model, "Add one mutton biryani too", _add(MUTTON), PREVIEW)
    assert "could not confirm whether your cart was changed" in turn["text"] and "did not change anything" not in turn["text"]
    assert not turn["done"]["awaiting_confirmation"]
    monkeypatch.undo()


def test_a_failed_change_withdraws_the_preview(make_user, model):
    client, chat = _start(make_user, model)
    turn = _final(client, chat, model, "Also add a mutton biryani", _batch(_op("add", MUTTON) | {"quantity_to_add": 9}), says="Done!")
    assert not turn["done"]["awaiting_confirmation"]
    client.chat("yes", chat)
    assert client.get("/api/orders")["orders"] == []

