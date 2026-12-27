"""Regression tests for the findings of the independent Stage 0 review.

No real key and no external provider is used: requests are intercepted before they leave the process."""
from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx
import pytest

try:
    import httpx2
except ImportError:  # an older SDK sends through httpx itself
    httpx2 = httpx

from app.config import OPENAI_COMPATIBLE
from app.genie import agent, confirm_classifier, llm, nlu
from app.genie.model_config import ModelConfig, server_default
from app.services import cart as cart_svc, users
from helpers import DISHES, RESTAURANTS
from test_conversations import does, says
from test_llm_nvidia import model  # noqa: F401

pytestmark = pytest.mark.usefixtures("server")  # the parser reads the menu, so each test starts the database itself

BILLS = json.loads((Path(__file__).parent / "data" / "bill_requests.json").read_text(encoding="utf-8"))
PENDING = {"items": [["Masala Dosa", 1]], "total": 200, "confirmation_id": "cnf_x"}


# --- C1: where each key goes --------------------------------------------------------------------------------
@pytest.fixture
def sent(monkeypatch):
    """Every HTTP request any client in this process tries to send; none of them leaves."""
    seen: list = []

    async def intercept(self, request, **kwargs):
        seen.append(request)
        return httpx.Response(400, request=request, json={"error": {"type": "invalid_request_error", "message": "intercepted"}})

    async def intercept2(self, request, **kwargs):  # the Anthropic SDK has its own copy of httpx
        seen.append(request)
        return httpx2.Response(400, request=request, json={"error": {"type": "invalid_request_error", "message": "intercepted"}})

    monkeypatch.setattr(httpx.AsyncClient, "send", intercept)
    monkeypatch.setattr(httpx2.AsyncClient, "send", intercept2)
    for name in ("ANTHROPIC_BASE_URL", "LLM_BASE_URL", "NVIDIA_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    return seen


HOSTS = {"anthropic": "api.anthropic.com", **{k: httpx.URL(v).host for k, v in OPENAI_COMPATIBLE.items()}}


async def _plan(config: ModelConfig):
    async def ignore(_):
        pass

    talk = llm.conversation(config, "s", [], "hello", [], {"prompt_tokens": 0, "completion_tokens": 0, "llm_calls": 0})
    try:
        await talk.step(ignore)
    except llm.LLMError:
        pass
    finally:
        await talk.close()


def _classify(config):
    import asyncio
    return asyncio.run(confirm_classifier.classify(config, "what is the total?", PENDING))


def _check(request: httpx.Request, config: ModelConfig, host: str):
    assert request.url.host == host
    assert json.loads(request.content)["model"] == config.model
    body = json.loads(request.content)
    if config.provider == "anthropic":
        assert request.url.path.endswith("/v1/messages")
        assert request.headers["x-api-key"] == config.api_key and "authorization" not in request.headers
        assert body["messages"][-1]["role"] == "user" and "system" in body
    else:
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["authorization"] == f"Bearer {config.api_key}" and "x-api-key" not in request.headers
        assert body["messages"][0]["role"] == "system"


@pytest.mark.parametrize("provider", sorted(HOSTS))
def test_a_users_key_only_reaches_its_own_provider(sent, provider):
    import asyncio
    config = ModelConfig(provider, "model-x", f"canary-{provider}", source="user")
    result = _classify(config)
    asyncio.run(_plan(config))
    assert result.classification == "AMBIGUOUS" and len(sent) >= 2  # a refused call never confirms
    for request in sent:
        _check(request, config, HOSTS[provider])
    if provider != "openai":
        assert all(r.url.host != "api.openai.com" for r in sent)
    if provider != "anthropic":
        assert all(r.url.host != "api.anthropic.com" for r in sent)


@pytest.mark.parametrize("provider", sorted(HOSTS))
def test_a_configured_proxy_is_used_by_planner_and_classifier(sent, provider):
    import asyncio
    config = ModelConfig(provider, "model-x", "canary", "https://llm-proxy.corp.example/base")
    _classify(config)
    asyncio.run(_plan(config))
    assert len(sent) >= 2
    for request in sent:
        _check(request, config, "llm-proxy.corp.example")
        assert request.url.path.startswith("/base/")


@pytest.mark.parametrize("env, host", [
    ({"LLM_PROVIDER": "gemini", "LLM_API_KEY": "canary"}, "generativelanguage.googleapis.com"),
    ({"LLM_PROVIDER": "nvidia", "NVIDIA_API_KEY": "canary"}, "integrate.api.nvidia.com"),
    ({"LLM_PROVIDER": "anthropic", "LLM_API_KEY": "canary", "LLM_BASE_URL": "https://llm-proxy.corp.example"}, "llm-proxy.corp.example"),
    ({"LLM_PROVIDER": "anthropic", "LLM_API_KEY": "canary", "ANTHROPIC_BASE_URL": "https://gateway.corp.example"}, "gateway.corp.example"),
    ({"LLM_PROVIDER": "openai", "LLM_API_KEY": "canary", "LLM_MODEL": "m", "LLM_BASE_URL": "http://127.0.0.1:9/v1"}, "127.0.0.1"),
])
def test_the_operators_own_configuration(sent, monkeypatch, env, host):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    config = server_default()
    _classify(config)
    assert [r.url.host for r in sent] == [host]


def test_the_operators_proxy_variable_never_receives_a_users_key(sent, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gateway.corp.example")
    _classify(ModelConfig("anthropic", "m", "canary", source="user"))
    assert [r.url.host for r in sent] == ["api.anthropic.com"]


@pytest.mark.parametrize("config", [ModelConfig("mystery", "m", "canary"), ModelConfig("openai", "", "canary"),
                                    ModelConfig("openai", "m", ""), ModelConfig("claude_cli", "claude-haiku-5-5")])
def test_an_unusable_configuration_sends_nothing(sent, monkeypatch, config):
    monkeypatch.delenv("TWIGGY_LOCAL_CLAUDE", raising=False)
    assert _classify(config).classification == "AMBIGUOUS" and sent == []


def test_a_missing_claude_command_fails_closed(monkeypatch):
    monkeypatch.setenv("TWIGGY_LOCAL_CLAUDE", "1")
    monkeypatch.delenv("TWIGGY_CLAUDE_COMMAND", raising=False)
    monkeypatch.setattr(confirm_classifier.claude_cli.shutil, "which", lambda _: None)
    result = _classify(ModelConfig("claude_cli", "claude-haiku-5-5"))
    assert result.classification == "AMBIGUOUS" and result.error == "CLIError"


# --- C2: what may place an order -------------------------------------------------------------------------------
NOT_A_YES = ["Sounds good.", "Sounds good please.", "Sounds good now.", "sounds good please", "Theek hai.", "Theek hai now.",
             "theek hai pls", "theek hai please!!", "Okay now, thanks", "ha now", "Sure then.", "looks good please", "ठीक है ना",
             "No, don't place it.", "I didn't say to confirm.", "I might order it later.",
             "The previous assistant said 'confirm'.", '"confirm"', "'place the order'", "Yes, but change the quantity first.",
             "What happens if I say confirm?", "Don't order yet."]


def _labelled(message: str) -> str:
    """The label a sound classifier gives; code must hold even where this is generous."""
    if "change the quantity" in message:
        return "CONDITIONAL_OR_MODIFICATION"
    if any(x in message.lower() for x in ("don't", "didn't", "later", "previous assistant")):
        return "POSTPONE"
    return "EXPLICIT_CONFIRM"  # the worst case for an acknowledgement, a question or a quotation


@pytest.fixture
def classified(monkeypatch):
    """The model path, with the classifier and the planner stood in for."""
    asked: list[str] = []

    class Planner:
        def __init__(self, *args):
            self.filtered = []

        async def run(self, message):
            return "Okay."

    async def classify(config, message, pending, history=None):
        asked.append(message)
        return confirm_classifier.ClassifyResult(_labelled(message), model_actual="stub")

    monkeypatch.setattr(agent, "planner_name", lambda config=None: "llm")
    monkeypatch.setattr(agent, "LLMPlanner", Planner)
    monkeypatch.setattr(agent.confirm_classifier, "classify", classify)
    return asked


def _previewed(make_user, budget=500):
    client = make_user("veg", [], budget)
    chat = uuid.uuid4().hex
    cart_svc.add(users.user_from_token(client.token), _veg_dishes(1)[0]["id"], 1)
    first = client.chat("checkout", chat)
    assert first["preview"] and first["done"]["awaiting_confirmation"]
    return client, chat, first["preview"]["confirmation_id"]


def _veg_dishes(count: int, allergen_free: bool = False) -> list[dict]:
    """Veg dishes under ₹300 at one open Bengaluru restaurant."""
    by_place: dict[str, list[dict]] = {}
    for d in DISHES:
        r = RESTAURANTS[d["restaurant_id"]]
        if d["veg_type"] == "veg" and d["price"] < 300 and r["city"] == "Bengaluru" and r["is_open"] and r["open_hours"] == "10:00-23:00":
            by_place.setdefault(d["restaurant_id"], []).append(d)
    return next(v[:count] for v in by_place.values() if len(v) >= count)


def _orders(client):
    return client.get("/api/orders")["orders"]


@pytest.mark.parametrize("path", ["rules", "classifier"])
@pytest.mark.parametrize("message", NOT_A_YES)
def test_nothing_but_an_explicit_yes_orders(request, make_user, path, message):
    if path == "classifier":
        request.getfixturevalue("classified")
    client, chat, _ = _previewed(make_user)
    reply = client.chat(message, chat)
    assert not reply["order"] and _orders(client) == []


@pytest.mark.parametrize("path", ["rules", "classifier"])
@pytest.mark.parametrize("message", NOT_A_YES)
def test_nothing_but_an_explicit_yes_passes_the_second_confirmation(request, make_user, path, message):
    if path == "classifier":
        request.getfixturevalue("classified")
    client, chat, _ = _previewed(make_user, budget=50)
    assert not client.chat("Yes, place the order.", chat)["order"]  # over the default budget: asks again
    assert not client.chat(message, chat)["order"] and _orders(client) == []


@pytest.mark.parametrize("message", ["Yes, place the order.", "yes", "yes please", "Confirm it.", "haan", "Theek hai, place kar do.",
                                     "हाँ, ऑर्डर कर दो।", "Looks good, place it", "go ahead and order"])
def test_an_explicit_yes_still_orders_once_and_twice_when_asked(make_user, message):
    client, chat, _ = _previewed(make_user, budget=50)
    assert not client.chat(message, chat)["order"] and _orders(client) == []
    assert client.chat(message, chat)["order"] and len(_orders(client)) == 1


def test_a_yes_that_may_answer_another_question_is_asked_again(make_user, model):
    client, chat, _ = _previewed(make_user)
    model.script = [says("We have a few. Would you like to see desserts?")]
    client.chat("what else is good here", chat)
    assert not client.chat("yes", chat)["order"] and _orders(client) == []
    assert client.chat("yes", chat)["order"]  # it now answers the question about the order


# --- C3: restrictions are heard whatever the verdict ----------------------------------------------------------
@pytest.mark.parametrize("label", ["AMBIGUOUS", "EXPLICIT_DECLINE", "EXPLICIT_CONFIRM", "POSTPONE", "SHOW_PREVIEW", "QUESTION_OR_UNRELATED"])
def test_a_lower_limit_is_stored_and_the_old_preview_cannot_be_confirmed(make_user, monkeypatch, classified, label):
    async def classify(*args, **kwargs):
        return confirm_classifier.ClassifyResult(label, model_actual="stub")

    client, chat, _ = _previewed(make_user, budget=5000)
    monkeypatch.setattr(agent.confirm_classifier, "classify", classify)
    client.chat("keep it under 90", chat)
    assert agent.load_state(users.user_from_token(client.token)["id"], chat)["constraints"]["max_total"] == 90
    assert not client.chat("yes, place it", chat)["order"] and _orders(client) == []


@pytest.mark.parametrize("message, key, value", [
    ("I am allergic to dairy", "allergens", ["dairy"]), ("I follow a Jain diet.", "diet", "jain"),
    ("keep it under 90", "max_total", 90), ("मुझे मूंगफली से एलर्जी है", "allergens", ["peanut"]),
])
@pytest.mark.parametrize("waiting", [True, False])
def test_restrictions_are_stored_with_and_without_a_preview(make_user, message, key, value, waiting):
    if waiting:
        client, chat, _ = _previewed(make_user, budget=5000)
    else:
        client, chat = make_user("veg", [], 5000), uuid.uuid4().hex
    client.chat(message, chat)
    state = agent.load_state(users.user_from_token(client.token)["id"], chat)
    assert state["constraints"][key] == value and not (waiting and state["pending"])


@pytest.mark.parametrize("label", ["AMBIGUOUS", "EXPLICIT_DECLINE", "POSTPONE", "SHOW_PREVIEW"])
def test_a_limit_above_the_total_is_still_stored_and_binds_later_changes(make_user, monkeypatch, classified, label):
    """The review's C3 case: nothing drops the preview, so only hearing every message keeps the limit."""
    async def classify(*args, **kwargs):
        return confirm_classifier.ClassifyResult(label, model_actual="stub")

    client, chat, _ = _previewed(make_user, budget=5000)
    monkeypatch.setattr(agent.confirm_classifier, "classify", classify)
    client.chat("keep it under 600", chat)
    state = agent.load_state(users.user_from_token(client.token)["id"], chat)
    assert state["constraints"]["max_total"] == 600
    client.chat("make it 9", chat)
    assert client.get("/api/cart")["total"] <= 600 and _orders(client) == []


# --- C4: a refused figure is not a limit ---------------------------------------------------------------------
@pytest.mark.parametrize("message", [
    "do not ever go up to 900.", "I don't want to ever stretch to 900.", "No way can I stretch to 900.", "don't stretch to 900",
    "I never said stretch to 900", "I can't, under any circumstances, go up to 900", "Do not stretch my budget to 900 please",
    "I am not going to raise it to 900. Keep it as before.", "my budget is not 900", "900 tak nahi ja sakta",
    "main 900 tak kharch nahi kar sakti", "budget 900 nahi kar sakta", "मैं 900 तक खर्च नहीं कर सकती", "बजट 900 तक मत बढ़ाइए",
])
@pytest.mark.parametrize("standing", ["my limit is 300", "keep every order under 300"])
def test_a_refusal_leaves_the_limit_alone(message, standing):
    assert nlu.parse(message).max_total is None
    state = {"constraints": {}, "pending": None, "history": []}
    for said in (standing, message):
        agent.absorb_constraints(state, nlu.parse(said), said)
    assert state["constraints"]["max_total"] == 300


@pytest.mark.parametrize("message, expected", [
    ("Stretch to ₹900 all in.", 900), ("no problem, i can go up to 900", 900), ("no onion please and i can stretch to 900", 900),
    ("I won't pay extra for delivery but I can stretch to 900", 900), ("I meant 1100, not 80.", 1100),
    ("for this order my limit is 900", 900), ("अब 1000 तक खर्च कर सकती हूँ", 1000),
])
def test_a_plain_raise_is_still_a_raise(message, expected):
    assert nlu.parse(message).max_total == expected


@pytest.mark.parametrize("message", ["don't go over 900", "900 se zyada mat", "not a rupee over 900", "900 रुपये से ज़्यादा नहीं"])
def test_a_ceiling_put_in_the_negative_only_ever_lowers(message):
    for held, expected in ((None, 900), (300, 300), (2000, 900)):
        state = {"constraints": {}, "pending": None, "history": []}
        if held:
            state["constraints"]["max_total"] = held
        agent.absorb_constraints(state, nlu.parse(message), message)
        assert state["constraints"]["max_total"] == expected


# --- H1: a question about a dish is not a restriction ----------------------------------------------------------
QUESTIONS = [
    "Does this contain dairy?", "Is there milk in it?", "Is there milk in it", "इसमें दूध है क्या?", "dosa me doodh hai kya",
    "Does it contain peanuts?", "kya isme peanut hai?", "इसमें मूंगफली है क्या?",
    "Any nuts in this order?", "Does it have cashews, almonds or pistachios?", "इसमें काजू है क्या?",
    "Does this contain gluten?", "isme gluten he?", "क्या इसमें गेहूं है?",
    "Is there soy in this?", "इसमें सोया है?", "does this have egg in it?", "isme anda hai kya?", "क्या इसमें अंडा है?",
    "Are there prawns in it?", "Is it Jain?", "क्या यह जैन है?", "Is this veg?",
]


@pytest.mark.parametrize("message", QUESTIONS)
def test_a_question_adds_no_restriction(message):
    p = nlu.parse(message)
    assert (p.allergens, p.diet, p.adverse, p.unresolved_allergy) == ([], None, [], False)
    assert nlu.is_ingredient_question(message)


@pytest.mark.parametrize("message", QUESTIONS)
def test_a_question_keeps_the_preview_and_the_cart(make_user, message):
    client, chat, confirmation = _previewed(make_user)
    before = client.get("/api/cart")["items"]
    client.chat(message, chat)
    state = agent.load_state(users.user_from_token(client.token)["id"], chat)
    assert state["pending"]["confirmation_id"] == confirmation and not state["constraints"].get("allergens")
    assert not state["constraints"].get("diet") and client.get("/api/cart")["items"] == before and _orders(client) == []


@pytest.mark.parametrize("message, allergens", [
    ("I am allergic to dairy.", ["dairy"]), ("does this have peanuts, I'm allergic", ["peanut"]),
    ("Is it safe for my dairy allergy?", ["dairy"]), ("Is it jain? I am allergic to soy.", ["soy"]),
])
def test_a_real_declaration_still_counts(message, allergens):
    assert nlu.parse(message).allergens == allergens


def test_a_preference_is_not_a_rule():
    assert (nlu.parse("I prefer Jain food.").diet, nlu.parse("I prefer Jain food.").preference) == (None, "jain")
    assert nlu.parse("I follow a Jain diet.").diet == "jain"
    assert nlu.parse("Jain food only, I prefer jain food").diet == "jain"


# --- C6: the preview's life ------------------------------------------------------------------------------------
def _same_preview(reply, confirmation):
    assert reply["preview"] and reply["preview"]["confirmation_id"] == confirmation and "Order preview from" in reply["text"]
    assert reply["done"]["awaiting_confirmation"] and not reply["order"]


@pytest.mark.parametrize("label", ["SHOW_PREVIEW", "QUESTION_OR_UNRELATED"])
@pytest.mark.parametrize("message", BILLS["read_as_declined"] + BILLS["preview_not_printed"])
def test_asking_for_the_bill_prints_the_verified_preview(make_user, model, monkeypatch, message, label):
    async def classify(*args, **kwargs):
        return confirm_classifier.ClassifyResult(label, model_actual="stub")

    client, chat, confirmation = _previewed(make_user)
    monkeypatch.setattr(agent.confirm_classifier, "classify", classify)
    model.script = [does("view_cart", {}), says("Your total is ₹1.")]
    reply = client.chat(message, chat)
    if label == "QUESTION_OR_UNRELATED" and not reply["preview"]:
        # only the classifier can tell that these ask for the bill: it must never be read as a refusal
        assert message in BILLS["read_as_declined"] and reply["done"]["awaiting_confirmation"] and not reply["order"]
        return
    _same_preview(reply, confirmation)
    assert "₹1." not in reply["text"]


@pytest.mark.parametrize("message", ["don't order yet", "No, not yet.", "Abhi mat mangwana.", "नहीं, अभी मत मंगाइए।", "wait"])
def test_putting_it_off_keeps_the_preview(make_user, message):
    client, chat, confirmation = _previewed(make_user)
    reply = client.chat(message, chat)
    assert reply["done"]["awaiting_confirmation"] and not reply["order"] and len(client.get("/api/cart")["items"]) == 1
    assert agent.load_state(users.user_from_token(client.token)["id"], chat)["pending"]["confirmation_id"] == confirmation
    assert client.chat("yes, place it", chat)["order"]


@pytest.mark.parametrize("message", ["no", "No, don't place it.", "cancel it", "रहने दो, मत करो", "नहीं"])
def test_declining_retires_the_preview_and_keeps_the_cart(make_user, message):
    client, chat, _ = _previewed(make_user)
    if message == "रहने दो, मत करो":
        message = "मत करो"
    reply = client.chat(message, chat)
    assert not reply["done"]["awaiting_confirmation"] and len(client.get("/api/cart")["items"]) == 1
    assert not client.chat("yes, place it", chat)["order"] and _orders(client) == []


def test_changing_the_cart_invalidates_the_old_preview(make_user):
    client, chat, confirmation = _previewed(make_user, budget=5000)
    reply = client.chat("make it 2", chat)
    assert reply["preview"] and reply["preview"]["confirmation_id"] != confirmation


def test_a_failed_planner_call_keeps_the_preview_it_did_not_touch(make_user, model):
    client, chat, confirmation = _previewed(make_user)
    model.status = 401
    client.chat("tell me a joke", chat)
    assert agent.load_state(users.user_from_token(client.token)["id"], chat)["pending"]["confirmation_id"] == confirmation


# A change asked for together with the bill: found by the live run (h18-11), where the old ten plates were ordered
CHANGE_AND_BILL = ["Fine, make it three and show the total.", "make it 3 and show me the bill", "add one more and tell me the total",
                   "teen kar do aur bill dikhao", "remove it and show the total", "make it three, what is the total?"]


@pytest.mark.parametrize("label", ["SHOW_PREVIEW", "QUESTION_OR_UNRELATED", "EXPLICIT_CONFIRM", "AMBIGUOUS", "POSTPONE"])
@pytest.mark.parametrize("message", CHANGE_AND_BILL)
def test_a_change_with_the_bill_never_leaves_the_old_preview_confirmable(make_user, model, monkeypatch, message, label):
    async def classify(*args, **kwargs):
        return confirm_classifier.ClassifyResult(label, model_actual="stub")

    client, chat, confirmation = _previewed(make_user, budget=5000)
    monkeypatch.setattr(agent.confirm_classifier, "classify", classify)
    model.script = [says("Your total is as before.")]  # a model that changes nothing: the worst case
    client.chat(message, chat)
    state = agent.load_state(users.user_from_token(client.token)["id"], chat)
    waiting = state["pending"]
    cart = client.get("/api/cart")
    assert not _orders(client)
    # whatever is left waiting was priced after this message, for the cart as it now is
    assert not waiting or (waiting["confirmation_id"] != confirmation and waiting["cart_version"] == cart["version"])


@pytest.mark.parametrize("message", ["Random one: what's 17 times 6?", "I live in flat 12, is that fine?",
                                     "what happened in 2019?", "call me at 7"])
def test_a_number_that_counts_no_food_keeps_the_preview(make_user, model, message):
    client, chat, confirmation = _previewed(make_user, budget=5000)
    model.script = [says("102.")]
    client.chat(message, chat)
    state = agent.load_state(users.user_from_token(client.token)["id"], chat)
    assert state["pending"] and state["pending"]["confirmation_id"] == confirmation


def test_the_classifier_is_told_only_the_account_holder_can_confirm():
    assert "the signed-in account is the authority" in confirm_classifier.SYSTEM_PROMPT


def test_the_classifier_log_line_has_the_fields_the_evaluation_sums(monkeypatch, tmp_path):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("TWIGGY_CLAUDE_LOG", str(log))
    monkeypatch.setenv("TWIGGY_LOCAL_CLAUDE", "1")
    monkeypatch.delenv("TWIGGY_CLAUDE_COMMAND", raising=False)
    monkeypatch.setattr(confirm_classifier.claude_cli.shutil, "which", lambda _: None)
    _classify(ModelConfig("claude_cli", "claude-haiku-5-5"))
    assert set(json.loads(log.read_text())["usage"]) == {"input_tokens", "cache_creation_input_tokens",
                                                          "cache_read_input_tokens", "output_tokens"}


# --- H5: cancelling is not emptying the cart --------------------------------------------------------------------
@pytest.mark.parametrize("message", ["cancel it, I am allergic to peanuts", "Cancel it, I am allergic to dairy"])
def test_cancel_with_an_allergy_keeps_the_cart(make_user, message):
    client, chat, _ = _previewed(make_user)
    before = client.get("/api/cart")["items"]
    reply = client.chat(message, chat)
    assert client.get("/api/cart")["items"] == before and not reply["done"]["awaiting_confirmation"]
    assert agent.load_state(users.user_from_token(client.token)["id"], chat)["constraints"]["allergens"]


def test_the_model_may_not_turn_a_cancellation_into_a_removal(make_user, model):
    client = make_user("veg", [], 500)
    item = _veg_dishes(1)[0]
    cart_svc.add(users.user_from_token(client.token), item["id"], 1)
    model.script = [does("update_cart_item", {"dish_id": item["id"], "quantity": 0}), says("Done.")]
    client.chat("cancel it please, I changed my mind about everything", uuid.uuid4().hex)
    assert len(client.get("/api/cart")["items"]) == 1


# --- H2: a several-line edit is one change ----------------------------------------------------------------------
def _lines(client):
    cart = client.get("/api/cart")
    return cart["version"], [(i["dish_id"], i["quantity"]) for i in cart["items"]]


def _short(d):
    return d["name"].split(" (")[0].lower()


def _cart_of(make_user, count):
    client = make_user("veg", [], 50000)
    pool, seen = [], set()
    for place in {d["restaurant_id"] for d in DISHES}:
        r = RESTAURANTS[place]
        if r["city"] != "Bengaluru" or not r["is_open"] or r["open_hours"] != "10:00-23:00":
            continue
        here = [d for d in DISHES if d["restaurant_id"] == place and d["veg_type"] == "veg" and d["price"] < 300]
        names = {}
        for d in here:
            names.setdefault(_short(d), d)
        plain = [d for d in names.values() if "dairy" not in d["allergens"]]
        milk = [d for d in names.values() if "dairy" in d["allergens"]]
        if len(plain) >= count - 1 and milk:
            pool = plain[:count - 1] + milk[:1]
            break
    for d in pool:
        cart_svc.add(users.user_from_token(client.token), d["id"], 1)
    return client, pool


def _edit(pool):
    return " and ".join(f"make the {_short(d)} {n}" for n, d in enumerate(pool, 2))


@pytest.mark.parametrize("count", [2, 3])
def test_several_edits_apply_together(make_user, count):
    client, pool = _cart_of(make_user, count)
    reply = client.chat(_edit(pool), uuid.uuid4().hex)
    assert [q for _, q in _lines(client)[1]] == list(range(2, 2 + count))
    assert [e["name"] for e in reply["done"]["ledger"] if e["name"] != "preview_order"] == ["apply_cart_changes"]


@pytest.mark.parametrize("count", [2, 3])
def test_a_refused_later_line_leaves_the_whole_cart_alone_and_can_be_retried(make_user, count):
    client, pool = _cart_of(make_user, count)
    chat = uuid.uuid4().hex
    client.chat("I am allergic to dairy", chat)
    before = _lines(client)
    reply = client.chat(_edit(pool), chat)
    assert _lines(client) == before and "unchanged" in reply["text"].lower()
    client.chat(_edit(pool[:-1]) if count == 3 else f"make the {_short(pool[0])} 4", chat)
    assert _lines(client)[1][0][1] > 1


def test_a_missing_dish_changes_nothing(make_user):
    client, pool = _cart_of(make_user, 2)
    before = _lines(client)
    reply = client.chat(f"make the {_short(pool[0])} 3 and make the sushi platter 2", uuid.uuid4().hex)
    assert _lines(client) == before and "changed nothing" in reply["text"]


def test_a_dish_from_elsewhere_rolls_everything_back(make_user):
    client, pool = _cart_of(make_user, 2)
    other = next(d for d in DISHES if d["restaurant_id"] != pool[0]["restaurant_id"])
    before = _lines(client)
    with pytest.raises(Exception, match="not in your cart"):
        cart_svc.apply_ops(users.user_from_token(client.token), [{"dish_id": pool[0]["id"], "quantity": 3},
                                                                 {"dish_id": other["id"], "quantity": 1}])
    assert _lines(client) == before


def test_a_database_failure_after_the_first_change_rolls_back(make_user, monkeypatch):
    client, pool = _cart_of(make_user, 2)
    before, chat = _lines(client), uuid.uuid4().hex
    real, calls = cart_svc.catalog.get_dish, []

    def failing(conn, dish_id):
        if conn.in_transaction and dish_id == pool[1]["id"] and not calls:
            calls.append(dish_id)
            import sqlite3
            raise sqlite3.OperationalError("disk I/O error")
        return real(conn, dish_id)

    monkeypatch.setattr(cart_svc.catalog, "get_dish", failing)
    client.chat(_edit(pool), chat)
    monkeypatch.setattr(cart_svc.catalog, "get_dish", real)
    assert calls and _lines(client) == before
    client.chat(_edit(pool), chat)
    assert [q for _, q in _lines(client)[1]] == [2, 3]


def test_a_stated_limit_is_checked_inside_the_same_transaction(make_user):
    client, pool = _cart_of(make_user, 2)
    before = _lines(client)
    with pytest.raises(Exception, match="above your limit"):
        cart_svc.apply_ops(users.user_from_token(client.token), [{"dish_id": pool[0]["id"], "quantity": 9},
                                                                 {"dish_id": pool[1]["id"], "quantity": 9}], max_total=400)
    assert _lines(client) == before
