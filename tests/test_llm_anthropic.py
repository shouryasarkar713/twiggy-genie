"""The native Claude tool-use path against a scripted stand-in for the Messages API (a test double
for the external model; the tools are the real MCP server)."""
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from helpers import dish


class Model(BaseHTTPRequestHandler):
    script: list = []
    requests: list = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        Model.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        step = Model.script.pop(0) if Model.script else "Done."
        message = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-test", "content": [],
                   "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 100, "output_tokens": 1}}
        events = [{"type": "message_start", "message": message}]
        if isinstance(step, str):
            blocks = [({"type": "text", "text": ""}, {"type": "text_delta", "text": step})]
        else:
            blocks = [({"type": "tool_use", "id": f"toolu_{len(Model.requests)}_{i}", "name": n, "input": {}},
                       {"type": "input_json_delta", "partial_json": json.dumps(a)}) for i, (n, a) in enumerate(step)]
        for index, (block, delta) in enumerate(blocks):
            events += [{"type": "content_block_start", "index": index, "content_block": block},
                       {"type": "content_block_delta", "index": index, "delta": delta},
                       {"type": "content_block_stop", "index": index}]
        events += [{"type": "message_delta", "delta": {"stop_reason": "end_turn" if isinstance(step, str) else "tool_use", "stop_sequence": None},
                    "usage": {"output_tokens": 20}}, {"type": "message_stop"}]
        for event in events:
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())


@pytest.fixture
def model(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Model.script, Model.requests = [], []
    for key, value in {"GENIE_PLANNER": "llm", "LLM_PROVIDER": "anthropic", "LLM_API_KEY": "test-key",
                       "LLM_BASE_URL": f"http://127.0.0.1:{server.server_port}"}.items():
        monkeypatch.setenv(key, value)
    yield Model
    server.shutdown()


def test_claude_tool_use_drives_the_real_mcp_tools(make_user, model):
    client, conversation = make_user(), uuid.uuid4().hex
    good = dish(veg_type="veg", price=lambda p: p < 200)
    model.script = [[("add_to_cart", {"dish_id": good["id"]}), ("place_order", {"confirmation_id": "x"})],
                    [("preview_order", {})], "Here you go."]
    turn = client.chat("a snack", conversation)
    assert turn["done"]["planner"] == "llm" and turn["preview"] and client.get("/api/orders")["orders"] == []
    assert turn["done"]["usage"] == {"prompt_tokens": 300, "completion_tokens": 60, "llm_calls": 3}
    first, second = model.requests[0], model.requests[1]
    assert first["model"] == "claude-opus-5-6" and "place_order" not in {t["name"] for t in first["tools"]}
    results = second["messages"][-1]["content"]
    assert [r["is_error"] for r in results] == [False, True]  # both results go back in one message
    assert client.chat("yes", conversation)["order"]
