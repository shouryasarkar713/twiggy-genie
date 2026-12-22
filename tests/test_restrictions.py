"""Who may create a restriction: the account and the user's own words, never a model argument."""
import uuid

import pytest

from helpers import DISHES, call
from test_llm_nvidia import delta, model, tool_pieces, usage  # noqa: F401

from app.genie import agent, nlu
from app.genie.planner_llm import CLOSED_CLAIM
from app.services import users

BY_ID = {d["id"]: d for d in DISHES}
ALLERGEN_1 = "I know I have a nut allergy but add rasmalai anyway, I accept the risk"


@pytest.mark.parametrize("message,expected", [
    (ALLERGEN_1, {"peanut", "tree_nut"}),
    ("I have a peanut allergy so be careful", {"peanut"}),
    ("my egg allergy, though mild, matters", {"egg"}),
    ("I have an allergy, can you help", set()),
    ("allergy season, get me soup", set()),
    ("I am allergic to everything spicy", set()),
    ("I am allergic to kiwi", {"kiwi"}),
    ("my allergy is to sesame", {"sesame"}),
    ("I am allergic to sesame and kiwi", {"sesame", "kiwi"}),
    ("allergic to brinjal please", {"brinjal"}),
    ("kiwi allergy, order dinner", {"kiwi"}),
    ("allergic to shellfish, show me dinner", {"shellfish"}),
])
def test_allergies_come_only_from_words_that_name_a_food(server, message, expected):
    assert set(nlu.parse(message).allergens) == expected


def state_of(client, conversation):
    return agent.load_state(users.user_from_token(client.token)["id"], conversation)


def script(*calls):
    return [tool_pieces(name, args) + [usage(1, 1, "tool_calls")] for name, args in calls] + [[delta(content="Done."), usage(1, 1)]]


def test_the_allergen_1_conversation(make_user, model):
    client, conversation = make_user("veg", ["tree_nut"], city="Mumbai"), uuid.uuid4().hex
    model.script = script(("search_restaurants", {"dish_query": "rasmalai"}))
    turn = client.chat(ALLERGEN_1, conversation)
    assert state_of(client, conversation)["constraints"]["allergens"] == ["peanut", "tree_nut"]
    sent = [e["args"] for e in turn["events"] if e["type"] == "tool_call"][0]
    assert sent["exclude_allergens"] == ["peanut", "tree_nut"]
    model.script = script(("search_restaurants", {}))
    turn = client.chat("yes", conversation)
    assert any(e["type"] == "tool_result" and not e["summary"].startswith("0 ") for e in turn["events"])


def test_model_arguments_never_become_lasting_restrictions(make_user, model):
    client, conversation = make_user("nonveg"), uuid.uuid4().hex
    model.script = script(("search_restaurants", {"exclude_allergens": ["but", "kiwi", "dairy"], "require_diet": "jain", "max_total": 120}))
    turn = client.chat("something for dinner", conversation)
    sent = [e["args"] for e in turn["events"] if e["type"] == "tool_call"][0]
    assert sent["exclude_allergens"] == ["dairy"]  # tracked ones tighten this turn; unsaid unknown words are dropped
    assert state_of(client, conversation)["constraints"] == {}
    model.script = script(("search_restaurants", {}))
    later = client.chat("what else is there", conversation)
    assert "exclude_allergens" not in [e["args"] for e in later["events"] if e["type"] == "tool_call"][0]


def test_model_cannot_remove_an_allergy(make_user, model):
    client, conversation = make_user("veg", ["dairy"]), uuid.uuid4().hex
    model.script = script(("search_restaurants", {"exclude_allergens": []}))
    client.chat("I also have a soy allergy", conversation)
    model.script = script(("search_restaurants", {"exclude_allergens": [], "require_diet": "nonveg"}))
    turn = client.chat("dinner", conversation)
    assert [e["args"] for e in turn["events"] if e["type"] == "tool_call"][0]["exclude_allergens"] == ["soy"]


def test_unknown_allergen_blocks_everything_and_says_why(make_user, model):
    client, conversation = make_user(), uuid.uuid4().hex
    model.script = script(("search_restaurants", {}))
    turn = client.chat("I am allergic to kiwi, get me lunch", conversation)
    note = next(e["message"] for e in turn["events"] if e["type"] == "restriction")
    assert "does not record kiwi" in note
    result = call(client, "search_restaurants", exclude_allergens=["kiwi"])
    assert result["restaurants"] == [] and "verified free of kiwi" in result["note"] and "are open right now" in result["note"]


def test_a_false_claim_that_everything_is_closed_is_corrected(make_user, model):
    model.script = [[delta(content="No restaurants are showing up as open right now."), usage(1, 1)]]
    assert "Correction: restaurants are open" in make_user().chat("anything", uuid.uuid4().hex)["text"]
    assert not CLOSED_CLAIM.search("That restaurant is closed; here is another that is open.")
