"""A stand-in for the `claude` command: emits the CLI's stream-json lines and calls the tools over MCP.

FAKE_CLAUDE picks the behaviour. No network beyond this machine and no allowance is used."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request

argv = sys.argv[1:]
scenario = os.environ.get("FAKE_CLAUDE", "text")
if argv == ["--version"]:
    print("2.1.346 (Claude Code)")
    raise SystemExit
if argv == ["auth", "status"]:  # the real one also names the account, which the application must not pass on
    print(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "team",
                      "email": "someone@example.com", "orgId": "org-canary", "accessToken": "token-canary"}))
    raise SystemExit
prompt = sys.stdin.buffer.read().decode("utf-8")
MODEL = "claude-haiku-5-5"
if log := os.environ.get("FAKE_CLAUDE_SEEN"):
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"argv": argv, "prompt": prompt, "cwd": os.getcwd(),
                                 "env": sorted(k for k in os.environ if k.startswith(("ANTHROPIC", "CLAUDE", "NVIDIA")))}) + "\n")


def emit(value) -> None:
    print(value if isinstance(value, str) else json.dumps(value), flush=True)


def stream(event) -> None:
    emit({"type": "stream_event", "event": event})


def message(blocks, stop, model=MODEL) -> None:
    stream({"type": "message_start", "message": {"model": model, "usage": {"input_tokens": 10, "output_tokens": 1}}})
    for index, block in enumerate(blocks):
        if block[0] == "text":
            stream({"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}})
            stream({"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": block[1]}})
        else:
            _, name, args, identifier = block
            stream({"type": "content_block_start", "index": index,
                    "content_block": {"type": "tool_use", "id": identifier, "name": name}})
            raw = args if isinstance(args, str) else json.dumps(args)
            stream({"type": "content_block_delta", "index": index, "delta": {"type": "input_json_delta", "partial_json": raw}})
    stream({"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 7}})
    stream({"type": "message_stop"})


def result(**extra) -> None:
    emit({"type": "result", "is_error": False, "modelUsage": {MODEL: {}}, **extra})


def mcp(method, params=None, token=None, identifier=1):
    config = json.load(open(argv[argv.index("--mcp-config") + 1], encoding="utf-8"))["mcpServers"]["genie"]
    headers = {**config["headers"], "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps({"jsonrpc": "2.0", "id": identifier, "method": method, "params": params or {}}).encode()
    with urllib.request.urlopen(urllib.request.Request(config["url"], body, headers), timeout=30) as reply:
        return json.loads(reply.read())["result"]


def tool(name, args, identifier):
    message([("tool", f"mcp__genie__{name}", args, identifier)], "tool_use")
    reply = mcp("tools/call", {"name": name, "arguments": args})
    return json.loads(reply["content"][0]["text"]), reply["isError"]


emit({"type": "system", "subtype": "init", "apiKeySource": "ANTHROPIC_API_KEY" if scenario == "api_key" else "none",
      "model": "claude-sonnet-5-6" if scenario == "init_model" else MODEL,
      "tools": ["Bash"] if scenario == "builtin_tools" else []})

if scenario == "text":
    message([("text", "What would you like?")], "end_turn")
    result()
elif scenario == "malformed":
    emit("this is not json")
elif scenario == "nameless_tool":
    message([("tool", "", {}, "t1")], "tool_use")
elif scenario == "bad_arguments":
    message([("tool", "mcp__genie__view_cart", "{not json", "t1")], "tool_use")
elif scenario == "empty":
    message([], "end_turn")
elif scenario == "refusal":
    message([("text", "No.")], "refusal")
elif scenario == "truncated":
    message([("text", "Half a sent")], "max_tokens")
elif scenario == "timeout":
    time.sleep(30)
elif scenario == "crash":
    sys.stderr.write("boom")
    sys.exit(3)
elif scenario == "auth":
    sys.stderr.write("Not logged in. Please run /login")
    sys.exit(1)
elif scenario == "rate_limit":
    emit({"type": "result", "is_error": True, "api_error_status": 429, "result": "Too many requests"})
elif scenario == "usage_limit":
    emit({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}})
elif scenario == "fallback":
    message([("text", "hello")], "end_turn", model="claude-sonnet-5-6")
elif scenario == "second_model":
    message([("text", "hello")], "end_turn")
    emit({"type": "result", "is_error": False, "modelUsage": {MODEL: {}, "claude-opus-5-6": {}}})
elif scenario == "mcp":
    mcp("initialize", {"protocolVersion": "2025-06-18"})
    names = [t["name"] for t in mcp("tools/list")["tools"]]
    content, failed = tool("view_cart", {}, "t1")
    message([("text", f"tools={','.join(names)} cart={content['items']} failed={failed}")], "end_turn")
    result()
elif scenario == "order":  # a small but real use of the application's tools
    if "masala dosa" not in prompt.split("The user's message now:")[-1]:
        message([("text", "Anything else?")], "end_turn")
    else:
        found, _ = tool("search_restaurants", {"dish_query": "masala dosa"}, "t1")
        dish = next(d["id"] for r in found["restaurants"] for d in r["matching_dishes"] if "masala dosa" in d["name"].lower())
        tool("add_to_cart", {"dish_id": dish, "quantity": 1}, "t2")
        message([("text", "Added.")], "end_turn")
    result()
