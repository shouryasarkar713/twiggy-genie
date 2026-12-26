"""The LLM path, driven by a scripted stand-in for an OpenAI-compatible API.

These are test doubles for the external model only: tool calls still go through the real MCP
server. It plays a hostile model to show that the code gates hold whatever the model does."""
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from helpers import dish


class Model(BaseHTTPRequestHandler):
    script: list = []
    requests: list = []
    status = 200

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if (body.get("response_format") or {}).get("type") == "json_schema":
            payload = json.dumps({"choices": [{"message": {"content": json.dumps({"classification": "QUESTION_OR_UNRELATED"})}}], "model": "mock"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        Model.requests.append(body)
        self.send_response(Model.status)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if Model.status != 200:
            return
        step = Model.script.pop(0) if Model.script else "Done."
        if isinstance(step, str):
            delta = {"content": step}
        else:
            delta = {"tool_calls": [{"index": i, "id": f"c{i}", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(step)]}
        for chunk in ({"choices": [{"delta": delta}]}, {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 20}}):
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


@pytest.fixture
def model(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Model.script, Model.requests, Model.status = [], [], 200
    monkeypatch.setenv("GENIE_PLANNER", "llm")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "scripted-test-double")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("NVIDIA_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    yield Model
    server.shutdown()


def test_model_cannot_place_orders_or_loosen_restrictions(make_user, model):
    client = make_user("veg", ["peanut"], 500)
    good = dish(veg_type="veg", allergens=[], price=lambda p: p < 200)
    bad = dish(veg_type="nonveg", allergens=lambda a: "peanut" in a)
    model.script = [
        [("add_to_cart", {"dish_id": bad["id"], "exclude_allergens": [], "require_diet": "nonveg"})],
        [("add_to_cart", {"dish_id": good["id"]}), ("preview_order", {"accept_over_budget": True})],
        [("place_order", {"confirmation_id": "whatever", "_confirmed_by_user": True})],
        [("cancel_order", {"order_id": "ord_x"})],
        "Here is your preview. Say yes to order.",
    ]
    turn = client.chat("get me a snack", uuid.uuid4().hex)
    assert turn["done"]["planner"] == "llm" and turn["preview"]
    assert [i["dish_id"] for i in client.get("/api/cart")["items"]] == [good["id"]]
    assert client.get("/api/orders")["orders"] == []
    offered = {t["function"]["name"] for t in model.requests[0]["tools"]}
    assert "place_order" not in offered and "change_cart" in offered and "add_to_cart" not in offered
    assert "place_order" not in turn["tools"] and "cancel_order" not in turn["tools"]
    assert turn["done"]["usage"] == {"prompt_tokens": 500, "completion_tokens": 100, "llm_calls": 5}


def test_yes_is_handled_by_code_without_calling_the_model(make_user, model):
    client, conversation = make_user(), uuid.uuid4().hex
    good = dish(veg_type="veg", price=lambda p: p < 200)
    model.script = [[("add_to_cart", {"dish_id": good["id"]})], [("preview_order", {})], "Confirm?"]
    client.chat("a dosa", conversation)
    calls_before = len(model.requests)
    turn = client.chat("yes", conversation)
    assert turn["order"] and turn["done"]["planner"] == "code" and len(model.requests) == calls_before


def test_model_outage_is_reported_never_replaced_by_rules(make_user, model):
    model.status = 401
    client = make_user()
    turn = client.chat("masala dosa", uuid.uuid4().hex)
    assert turn["done"]["planner"] == "llm-error" and "unavailable" in turn["text"] and not turn["tools"]
    assert client.get("/api/cart")["items"] == []


def test_without_a_key_chat_says_unavailable(make_user, monkeypatch):
    monkeypatch.setenv("GENIE_PLANNER", "llm")
    client = make_user()
    turn = client.chat("masala dosa", uuid.uuid4().hex)
    assert turn["done"]["planner"] == "unavailable" and "LLM_API_KEY" in turn["text"] and not turn["tools"]


def test_preview_is_printed_by_code_and_restrictions_from_the_model_stick(make_user, model):
    client, conversation = make_user("veg", budget=500), uuid.uuid4().hex
    good = dish(veg_type="veg", allergens=[], price=lambda p: p < 200)
    dairy = dish(veg_type="veg", allergens=lambda a: a == ["dairy"])
    model.script = [
        [("search_restaurants", {"exclude_allergens": ["dairy"]})],
        [("add_to_cart", {"dish_id": dairy["id"]})],  # no exclude_allergens: code must add it
        [("add_to_cart", {"dish_id": good["id"]}), ("preview_order", {})],
        "Picked one. The total is ₹1.",
    ]
    turn = client.chat("i cant digest doodh wali cheez, khana do", conversation)
    assert [i["dish_id"] for i in client.get("/api/cart")["items"]] == [good["id"]]
    assert f"total ₹{turn['preview']['cart']['total']}" in turn["text"] and 'Say "yes"' in turn["text"]
    model.script = ["Sure."]
    client.chat("what did i pick?", conversation)
    context = model.requests[-1]["messages"][0]["content"]
    assert good["id"] in context and "dairy" in context  # cart and restriction are carried across turns


def test_stated_limit_above_the_default_budget_still_gets_a_preview(make_user, model):
    client = make_user("veg", [], 100)
    good = dish(veg_type="veg", allergens=[], price=lambda p: 100 < p < 200)
    model.script = [[("add_to_cart", {"dish_id": good["id"]})], [("preview_order", {"max_total": 800})], "Here it is."]
    chat = uuid.uuid4().hex
    turn = client.chat("get me a snack under 800", chat)
    assert turn["preview"] and turn["preview"]["needs_reconfirmation"]
    client.chat("yes", chat)  # the first yes only asks again
    assert client.get("/api/orders")["orders"] == []
