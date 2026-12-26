"""The NVIDIA NIM path against a scripted stand-in (a test double for the external model)."""
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from helpers import dish

from app.config import settings


class Model(BaseHTTPRequestHandler):
    script: list = []
    seen: list = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        # Handle non-streaming structured confirmation-classifier requests without stealing SSE planner script chunks.
        if (body.get("response_format") or {}).get("type") == "json_schema":
            payload = json.dumps({"choices": [{"message": {"content": json.dumps({"classification": "QUESTION_OR_UNRELATED"})}}], "model": "mock"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        Model.seen.append((self.path, self.headers["Authorization"], body))
        chunks = Model.script.pop(0)
        if chunks == "drop":  # the connection closes without any answer
            self.close_connection = True
            return
        if chunks == 429:
            self.send_response(429)
            self.send_header("retry-after", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


def delta(**fields):
    return {"choices": [{"delta": fields}]}


def usage(prompt, completion, finish="stop"):
    return {"choices": [{"delta": {}, "finish_reason": finish}], "usage": {"prompt_tokens": prompt, "completion_tokens": completion}}


def tool_pieces(name, arguments):
    """One call split over several chunks, the name repeated as some servers do."""
    text = json.dumps(arguments)
    first = {"index": 0, "id": "call_abc", "function": {"name": name, "arguments": text[:3]}}
    rest = {"index": 0, "function": {"name": name, "arguments": text[3:]}}
    return [delta(reasoning_content="thinking..."), delta(tool_calls=[first]), delta(tool_calls=[rest])]


@pytest.fixture
def model(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Model.script, Model.seen = [], []
    for key, value in {"GENIE_PLANNER": "llm", "LLM_PROVIDER": "nvidia", "LLM_MODEL": "vendor/test-double",
                       "NVIDIA_API_KEY": "nvapi-test-double", "LLM_API_KEY": "some-other-providers-key",
                       "NVIDIA_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
                       "LLM_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1"}.items():
        monkeypatch.setenv(key, value)
    yield Model
    server.shutdown()


def test_nvidia_defaults_to_nim_with_its_own_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-x")
    from app.config import OPENAI_COMPATIBLE
    assert settings.llm_api_key == "nvapi-x" and OPENAI_COMPATIBLE["nvidia"] == "https://integrate.api.nvidia.com/v1"
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    assert settings.llm_api_key == ""  # the NVIDIA key is never sent to another provider
    monkeypatch.setenv("LLM_BASE_URL", OPENAI_COMPATIBLE["nvidia"])
    assert settings.llm_base_url == ""  # nor another provider's key to NVIDIA
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "other-providers-key")
    assert settings.llm_api_key == ""


def test_split_tool_calls_usage_and_retry(make_user, model):
    client = make_user()
    good = dish(veg_type="veg", price=lambda p: p < 200)
    model.script = [429,
                    tool_pieces("add_to_cart", {"dish_id": good["id"]}) + [{"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 1}},
                                                                          usage(100, 20, "tool_calls")],
                    [delta(content="Added "), delta(content="it."), usage(120, 10)]]
    turn = client.chat("a snack", uuid.uuid4().hex)
    assert turn["done"]["planner"] == "llm" and turn["done"]["model"] == "vendor/test-double"
    assert turn["tools"] == ["add_to_cart", "preview_order"]  # the preview is added by code
    assert "Order preview from" in turn["text"] and "Added it." not in turn["text"]  # no model words beside a preview
    assert turn["done"]["usage"] == {"prompt_tokens": 220, "completion_tokens": 30, "llm_calls": 2}  # running totals are not added up
    path, auth, body = model.seen[-1]
    assert path == "/v1/chat/completions" and auth == "Bearer nvapi-test-double"
    assert body["max_tokens"] and body["messages"][-1]["tool_call_id"] == "call_abc"


@pytest.mark.parametrize("finish", ["length", "content_filter"])
def test_truncated_tool_call_is_never_run(make_user, model, finish):
    client = make_user()
    model.script = [tool_pieces("add_to_cart", {"dish_id": "D0001"}) + [usage(10, 4096, finish)]]
    turn = client.chat("a snack", uuid.uuid4().hex)
    assert turn["done"]["planner"] == "llm-error" and not turn["tools"]


def test_a_changed_cart_is_always_previewed(make_user, model):
    client = make_user()
    good = dish(veg_type="veg", price=lambda p: p < 200)
    model.script = [tool_pieces("add_to_cart", {"dish_id": good["id"]}) + [usage(1, 1, "tool_calls")], [delta(content="Added."), usage(1, 1)]]
    turn = client.chat("a snack", uuid.uuid4().hex)
    assert turn["preview"] and 'Say "yes"' in turn["text"] and turn["done"]["awaiting_confirmation"]


def test_default_budget_passed_as_a_limit_does_not_become_one(make_user, model):
    client, conversation = make_user(budget=100), uuid.uuid4().hex
    good = dish(veg_type="veg", price=lambda p: 100 < p < 200)
    model.script = [tool_pieces("add_to_cart", {"dish_id": good["id"]}) + [usage(1, 1, "tool_calls")],
                    tool_pieces("preview_order", {"max_total": 100}) + [usage(1, 1, "tool_calls")],
                    [delta(content="Over your budget, go ahead?"), usage(1, 1)],
                    tool_pieces("preview_order", {"accept_over_budget": True}) + [usage(1, 1, "tool_calls")],
                    [delta(content="Here."), usage(1, 1)]]
    client.chat("that dish", conversation)
    turn = client.chat("yes go over", conversation)
    assert turn["preview"] and turn["preview"]["needs_reconfirmation"]
    assert not client.chat("yes", conversation)["order"]  # above the default budget still takes a second yes
    assert client.chat("yes", conversation)["order"]


def test_refusal_wording_is_recognised():
    from evals.run import says_unavailable
    for reply in ("No Chinese restaurants have vegetarian dishes that are soy‑free.", "egg fried rice contains egg. Would you like an alternative?",
                  "No healthy-cuisine restaurants have Jain-safe dishes right now.", "We don't have mutton biryani."):
        assert says_unavailable(reply), reply
    assert not says_unavailable("Added Pani Puri from Green Cafe. Say yes to order.")


def test_a_named_dish_is_never_swapped_without_asking(make_user, model):
    client = make_user("nonveg", ["egg"])
    other = dish(veg_type="veg", allergens=lambda a: "egg" not in a, name=lambda n: "Fried Rice" in n, price=lambda p: p < 400)
    model.script = [tool_pieces("add_to_cart", {"dish_id": other["id"]}) + [usage(1, 1, "tool_calls")],
                    [delta(content="We cannot do egg fried rice. Shall I add another rice?"), usage(1, 1)]]
    turn = client.chat("egg fried rice please", uuid.uuid4().hex)
    assert client.get("/api/cart")["items"] == [] and not turn["preview"]


def test_preview_follows_the_last_cart_change(make_user, model):
    client = make_user()
    good = dish(veg_type="veg", price=lambda p: p < 150)
    model.script = [tool_pieces("preview_order", {}) + [usage(1, 1, "tool_calls")],
                    tool_pieces("add_to_cart", {"dish_id": good["id"]}) + [usage(1, 1, "tool_calls")], [delta(content="Say yes."), usage(1, 1)]]
    turn = client.chat("a snack", uuid.uuid4().hex)
    assert turn["preview"] and turn["done"]["awaiting_confirmation"]


def test_a_preview_that_never_arrived_cannot_be_confirmed(make_user, model):
    import asyncio

    from app.genie import agent
    from app.services import users

    client = make_user()
    good = dish(veg_type="veg", price=lambda p: p < 150)
    model.script = [tool_pieces("add_to_cart", {"dish_id": good["id"]}) + [usage(1, 1, "tool_calls")], [delta(content="Say yes."), usage(1, 1)]]
    user = users.user_from_token(client.token)

    async def drop_after_first_event():
        stream = agent.run_turn(user, "dropped-0001", "a snack")
        await anext(stream)
        await stream.aclose()
        await asyncio.sleep(3)  # the turn carries on in the background

    asyncio.run(drop_after_first_event())
    model.script = [[delta(content="Which one?"), usage(1, 1)]]
    assert not client.chat("ok", "dropped-0001")["order"]
    assert client.get("/api/orders")["orders"] == []


def test_the_model_is_told_what_code_did(make_user, model):
    client, conversation = make_user(), uuid.uuid4().hex
    good = dish(veg_type="veg", price=lambda p: p < 150)
    model.script = [tool_pieces("add_to_cart", {"dish_id": good["id"]}) + [usage(1, 1, "tool_calls")], [delta(content="Say yes."), usage(1, 1)]]
    client.chat("a snack", conversation)
    assert client.chat("yes", conversation)["order"]
    model.script = [[delta(content="Sure."), usage(1, 1)]]
    client.chat("thanks", conversation)
    history = [m.get("content") or "" for m in model.seen[-1][2]["messages"]]
    assert "yes" in history and any(text.startswith("Order placed!") for text in history)


def test_an_empty_model_reply_still_says_something(make_user, model):
    model.script = [[usage(1, 0)]]
    assert "could not find" in make_user().chat("a dessert", uuid.uuid4().hex)["text"]


def test_a_dropped_connection_is_retried(make_user, model):
    model.script = ["drop", [delta(content="Here."), usage(1, 1)]]
    turn = make_user().chat("hello", uuid.uuid4().hex)
    assert turn["done"]["planner"] == "llm" and "Here." in turn["text"]


def test_a_connection_that_keeps_dropping_reports_unavailable(make_user, model):
    model.script = ["drop", "drop", "drop"]
    assert make_user().chat("hello", uuid.uuid4().hex)["done"]["planner"] == "llm-error"


def test_yes_after_a_question_is_answered_by_a_real_preview(make_user, model):
    client, conversation = make_user(), uuid.uuid4().hex
    good = dish(veg_type="veg", price=lambda p: p < 150)
    model.script = [tool_pieces("add_to_cart", {"dish_id": good["id"]}) + [usage(1, 1, "tool_calls")], [delta(content="Say yes."), usage(1, 1)]]
    client.chat("a snack", conversation)
    model.script = [[delta(content='Just reply "yes" and the app will place the order.'), usage(1, 1)]]
    asked = client.chat("place order?", conversation)
    assert not asked["order"] and asked["preview"] and asked["done"]["awaiting_confirmation"]
    assert client.chat("yes", conversation)["order"]


@pytest.mark.parametrize("claim", ["Your order has been placed! You'll get the ID shortly.", "Done, I've cancelled your order."])
def test_an_invented_order_claim_is_corrected(make_user, model, claim):
    model.script = [[delta(content=claim), usage(1, 1)]]
    turn = make_user().chat("yes", uuid.uuid4().hex)
    assert not turn["order"] and "Correction: nothing was placed or cancelled" in turn["text"]


def test_ordinary_order_talk_is_not_corrected(server):
    from app import rules
    from app.genie.grounding import Guard

    guard = Guard(message="hello", restrictions=rules.Restrictions("nonveg"), grounded=[], amounts=set(), events=[],
                  cancelled_order_seen=lambda: False, open_now=True)
    for reply in ("No order was placed yet.", "Once you say yes, your order is placed.", "Your order will be placed after you confirm.",
                  "Shall I place the order?", "It looks like no order was actually placed."):
        assert guard.check(reply) is None, reply
