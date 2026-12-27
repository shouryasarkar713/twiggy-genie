"""R1 regression tests: turn-level context normalization vs strict MCP schemas.

Exercises the real FastAPI + Streamable HTTP `/mcp` path with all new runtime flags disabled.
"""
from __future__ import annotations

import asyncio

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.config import settings
from app.genie import agent, tools as mcp_tools
from app.genie.planner_llm import SYSTEM
from app.services import cart, users
from app.services.users import issue_token


def _iter_object_schemas(node: dict, path: str = "root"):
    if not isinstance(node, dict):
        return
    if node.get("type") == "object" or "properties" in node:
        yield path, node
    for key, value in node.items():
        if key == "$defs" and isinstance(value, dict):
            for def_name, def_schema in value.items():
                yield from _iter_object_schemas(def_schema, f"{path}.$defs.{def_name}")
        elif key == "properties" and isinstance(value, dict):
            for prop_name, prop_schema in value.items():
                yield from _iter_object_schemas(prop_schema, f"{path}.properties.{prop_name}")
        elif key == "items" and isinstance(value, dict):
            yield from _iter_object_schemas(value, f"{path}.items")
        elif key in ("anyOf", "oneOf", "allOf") and isinstance(value, list):
            for idx, branch in enumerate(value):
                yield from _iter_object_schemas(branch, f"{path}.{key}[{idx}]")


def _make_user(name: str = "R1 Tester", budget: int = 2000) -> dict:
    return users.create_user(
        email=None,
        password=None,
        name=name,
        diet="nonveg",
        allergens=[],
        budget=budget,
        city="Hyderabad",
    )


def _find_dish_and_restaurant(user_id: str) -> tuple[str, str]:
    async def work():
        events = []

        async def emit(ev):
            events.append(ev)

        state = {"pending": None, "constraints": {}, "history": [], "default_budget": 2000}
        async with mcp_tools.connect(user_id, state, emit, "order paneer") as tools:
            found = await tools.call("search_restaurants", dish_query="paneer")
            assert found["ok"] and found["restaurants"]
            rest = found["restaurants"][0]
            dish = rest["matching_dishes"][0]
            return rest["id"], dish["id"]

    return asyncio.run(work())


def test_r1_planner_prompt_distinguishes_tool_args_and_context():
    assert "only to tools that accept them" in SYSTEM
    assert "never pass user_id" in SYSTEM
    assert "get_menu: max_price" in SYSTEM
    assert "get_suggestions: max_total" in SYSTEM


def test_r1_all_four_reported_examples_and_behavioral_effects(server, monkeypatch):
    monkeypatch.setenv("GENIE_FSM_ENABLED", "0")
    monkeypatch.setenv("GENIE_INTENT_SHADOW", "0")
    monkeypatch.setenv("GENIE_REPLIES_ENABLED", "0")
    monkeypatch.setenv("GENIE_TELEMETRY_ENABLED", "0")

    user = _make_user(budget=2000)
    rid, dish_id = _find_dish_and_restaurant(user["id"])
    cart.add(user, dish_id, 1)

    async def work():
        emitted: list[dict] = []

        async def emit(ev: dict):
            emitted.append(ev)

        state = {"pending": None, "constraints": {}, "history": [], "default_budget": 2000}
        async with mcp_tools.connect(user["id"], state, emit, "order paneer under 30 minutes") as tools:
            # 1. preview_order(max_eta_minutes=60) succeeds and captures turn max_eta
            r1 = await tools.call("preview_order", max_eta_minutes=60)
            assert r1["ok"], r1
            assert tools.turn["max_eta"] == 60
            eta = r1["preview"]["cart"]["eta_minutes"]

            # Lower max_eta actually triggers the ETA notice on preview_order
            state["pending"] = None
            tools.turn.clear()
            emitted.clear()
            r1_tight = await tools.call("preview_order", max_eta_minutes=max(1, eta - 1))
            assert r1_tight["ok"], r1_tight
            assert tools.turn["max_eta"] == max(1, eta - 1)
            assert any(e["type"] == "notice" and "minutes" in e["message"] for e in emitted)

            # 2. get_suggestions(max_eta_minutes=30) succeeds, captures turn max_eta, and affects preview_order
            state["pending"] = None
            tools.turn.clear()
            emitted.clear()
            tight_eta = max(1, eta - 1)
            r2 = await tools.call("get_suggestions", max_eta_minutes=tight_eta)
            assert r2["ok"], r2
            assert tools.turn["max_eta"] == tight_eta
            p2 = await tools.call("preview_order")
            assert p2["ok"], p2
            assert any(e["type"] == "notice" and str(tight_eta) in e["message"] for e in emitted)

            # 3. get_menu(restaurant_id, max_total=...) succeeds, keeps restaurant_id, captures turn max_total,
            #    and enforces it on a later preview_order
            state["pending"] = None
            tools.turn.clear()
            r3 = await tools.call("get_menu", restaurant_id=rid, max_total=50)
            assert r3["ok"], r3
            assert r3["restaurant"]["id"] == rid
            assert tools.turn["max_total"] == 50
            p3 = await tools.call("preview_order")
            assert not p3["ok"] and p3["error"]["code"] == "OVER_BUDGET"

            # 4. view_cart(max_total=...) succeeds, captures turn max_total, and enforces it on preview_order
            state["pending"] = None
            tools.turn.clear()
            r4 = await tools.call("view_cart", max_total=50)
            assert r4["ok"], r4
            assert tools.turn["max_total"] == 50
            p4 = await tools.call("preview_order")
            assert not p4["ok"] and p4["error"]["code"] == "OVER_BUDGET"

            # Stage path also accepts turn context while preserving strict validation
            state["pending"] = None
            tools.turn.clear()
            s1 = await tools.stage("add_to_cart", dish_id=dish_id, quantity=1, max_total=900)
            assert s1["ok"], s1
            assert tools.turn["max_total"] == 900
            # Staged view_cart shortcut also accepts and records turn context
            sv = await tools.call("view_cart", max_total=400)
            assert sv["ok"], sv
            assert tools.turn["max_total"] == 400
            tools.discard()

            # search_restaurants(max_total=...) stays scoped to search and does not leak into turn max_total
            tools.turn.clear()
            sr = await tools.call("search_restaurants", dish_query="paneer", max_total=250)
            assert sr["ok"], sr
            assert "max_total" not in tools.turn

            # Default budget passed on view_cart/get_menu does not become a hard turn limit
            tools.turn.clear()
            assert (await tools.call("view_cart", max_total=2000))["ok"]
            assert "max_total" not in tools.turn
            assert (await tools.call("get_menu", restaurant_id=rid, max_total=2000))["ok"]
            assert "max_total" not in tools.turn

    asyncio.run(work())


def test_r1_invalid_context_unknown_args_and_forged_user_id_rejected(server):
    user = _make_user(name="Victim", budget=2000)
    other = _make_user(name="Other", budget=2000)
    rid, dish_id = _find_dish_and_restaurant(user["id"])
    cart.add(user, dish_id, 1)
    cart.add(other, dish_id, 3)

    async def work():
        async def emit(_ev):
            pass

        state = {"pending": None, "constraints": {}, "history": [], "default_budget": 2000}
        async with mcp_tools.connect(user["id"], state, emit, "show my cart") as tools:
            # Invalid turn-context types and values
            for bad_val in (0, -5, "500", True, False, 12.5):
                res = await tools.call("view_cart", max_total=bad_val)
                assert not res["ok"] and res["error"]["code"] == "INVALID_ARGUMENTS", (bad_val, res)
                assert "max_total" not in tools.turn

                res_eta = await tools.call("preview_order", max_eta_minutes=bad_val)
                assert not res_eta["ok"] and res_eta["error"]["code"] == "INVALID_ARGUMENTS", (bad_val, res_eta)
                assert "max_eta" not in tools.turn

            # Unknown arguments rejected and do NOT latch context passed beside them
            bad = await tools.call("preview_order", max_eta_minutes=20, bogus_arg=1)
            assert not bad["ok"] and bad["error"]["code"] == "INVALID_ARGUMENTS"
            assert "max_eta" not in tools.turn

            bad_menu = await tools.call("get_menu", restaurant_id=rid, discount=99)
            assert not bad_menu["ok"] and bad_menu["error"]["code"] == "INVALID_ARGUMENTS"

            # Forged user_id rejected and authenticated identity preserved
            for name, args in (
                ("view_cart", {"user_id": other["id"]}),
                ("get_menu", {"restaurant_id": rid, "user_id": other["id"]}),
                ("preview_order", {"user_id": other["id"]}),
            ):
                forged = await tools.call(name, **args)
                assert not forged["ok"] and forged["error"]["code"] == "INVALID_ARGUMENTS", (name, forged)

            own_cart = await tools.call("view_cart")
            assert own_cart["ok"]
            assert sum(i["quantity"] for i in own_cart["cart"]["items"]) == 1

    asyncio.run(work())


def test_r1_external_mcp_clients_still_face_strict_schemas(server):
    user = _make_user(name="External Client", budget=2000)
    other = _make_user(name="External Other", budget=2000)
    rid, dish_id = _find_dish_and_restaurant(user["id"])
    cart.add(user, dish_id, 1)

    async def work():
        headers = {"Authorization": f"Bearer {issue_token(user['id'])}"}
        async with httpx.AsyncClient(headers=headers, timeout=30, limits=httpx.Limits(max_keepalive_connections=0)) as http:
            async with streamable_http_client(settings.internal_mcp_url, http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    assert listed.tools
                    for tool in listed.tools:
                        assert tool.inputSchema.get("additionalProperties") is False, tool.name
                        for path, obj_schema in _iter_object_schemas(tool.inputSchema, tool.name):
                            assert obj_schema.get("additionalProperties") is False, path

                    for name, args in (
                        ("preview_order", {"max_eta_minutes": 60}),
                        ("get_suggestions", {"max_eta_minutes": 30}),
                        ("get_menu", {"restaurant_id": rid, "max_total": 500}),
                        ("view_cart", {"max_total": 500}),
                        ("view_cart", {"user_id": other["id"]}),
                        ("view_cart", {"unexpected": True}),
                        (
                            "apply_cart_changes",
                            {
                                "operations": [
                                    {"action": "add", "dish_id": dish_id, "quantity_to_add": 1, "extra_nested": 123}
                                ],
                                "expected_version": 1,
                            },
                        ),
                    ):
                        resp = await session.call_tool(name, args)
                        assert resp.isError is True, (name, args, resp)

    asyncio.run(work())


def test_r1_planner_path_run_turn_handles_turn_context_args(server, monkeypatch):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    user = _make_user(name="Planner Turn", budget=2000)
    rid, dish_id = _find_dish_and_restaurant(user["id"])
    cart.add(user, dish_id, 1)

    steps = [
        [
            ("get_menu", {"restaurant_id": rid, "max_total": 900}),
            ("preview_order", {"max_eta_minutes": 1}),
        ],
        "Here is your preview.",
    ]

    class FakeModel(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if (body.get("response_format") or {}).get("type") == "json_schema":
                payload = json.dumps({
                    "choices": [{"message": {"content": json.dumps({"classification": "QUESTION_OR_UNRELATED"})}}],
                    "model": "mock",
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            step = steps.pop(0) if steps else "Done."
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if isinstance(step, str):
                delta = {"content": step}
            else:
                delta = {"tool_calls": [
                    {"index": i, "id": f"c{i}", "function": {"name": n, "arguments": json.dumps(a)}}
                    for i, (n, a) in enumerate(step)
                ]}
            for chunk in ({"choices": [{"delta": delta}]}, {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 10}}):
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("GENIE_PLANNER", "llm")
        monkeypatch.setenv("LLM_PROVIDER", "openai")
        monkeypatch.setenv("LLM_MODEL", "scripted-r1-double")
        monkeypatch.setenv("LLM_API_KEY", "test-key")
        monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{httpd.server_port}/v1")
        monkeypatch.setenv("NVIDIA_BASE_URL", f"http://127.0.0.1:{httpd.server_port}/v1")

        events = []

        async def run():
            async for ev in agent.run_turn(user, None, "show me the bill"):
                events.append(ev)

        asyncio.run(run())
        done = [e for e in events if e["type"] == "done"]
        assert done and done[0]["planner"] == "llm"
        ledger = {(e["name"], e["ok"]) for e in done[0]["ledger"]}
        assert ("get_menu", True) in ledger
        assert ("preview_order", True) in ledger, f"ledger={[(e['name'], e['ok'], e['code'], e['args']) for e in done[0]['ledger']]!r}"
        assert any(e["type"] == "notice" and "1" in e["message"] for e in events)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_r3_save_state_conflict_after_committed_cart_action_does_not_advise_blind_retry(server, monkeypatch):
    from app.genie.fsm_store import OptimisticConcurrencyError

    user = _make_user(name="R3 Conflict", budget=2000)
    _rid, dish_id = _find_dish_and_restaurant(user["id"])
    cart.add(user, dish_id, 1)

    def failing_save(*_args, **_kwargs):
        raise OptimisticConcurrencyError("conv_r3", 0)

    monkeypatch.setenv("GENIE_PLANNER", "rules")
    monkeypatch.setattr(agent, "save_state", failing_save)

    async def run(msg: str):
        out = []
        async for ev in agent.run_turn(user, None, msg):
            out.append(ev)
        return out

    # Committed cart mutation before save_state conflict must NOT tell user to retry blindly
    events = asyncio.run(run("clear my cart"))
    done = [e for e in events if e["type"] == "done"]
    errs = [e for e in events if e["type"] == "error"]
    assert done and done[0]["awaiting_confirmation"] is False
    assert any(e["ok"] and e["name"] == "clear_cart" for e in done[0]["ledger"])
    assert errs
    msg_text = errs[-1]["message"].lower()
    assert "cart or order was updated" in msg_text
    assert "check your cart or orders" in msg_text
    assert "and retry" not in msg_text

    # Read-only turn conflict may still instruct user to refresh and retry
    ro_events = asyncio.run(run("show my cart"))
    ro_errs = [e for e in ro_events if e["type"] == "error"]
    assert ro_errs and "refresh and retry" in ro_errs[-1]["message"].lower()


def test_r3_save_state_conflict_dry_run_and_uncertain_mutating_outcomes(server, monkeypatch):
    from app.genie.fsm_store import OptimisticConcurrencyError
    from app.genie.planner_rules import RulesPlanner

    user = _make_user(name="R3 Edge Cases", budget=2000)
    _rid, dish_id = _find_dish_and_restaurant(user["id"])
    initial_cart = cart.add(user, dish_id, 1)
    live_version = initial_cart["version"]

    def failing_save(*_args, **_kwargs):
        raise OptimisticConcurrencyError("conv_r3_edges", 0)

    monkeypatch.setenv("GENIE_PLANNER", "rules")
    monkeypatch.setattr(agent, "save_state", failing_save)

    async def run_with_action(action):
        async def fake_run(self, _message: str, _parsed):
            await action(self.tools)
            return "Done."

        monkeypatch.setattr(RulesPlanner, "run", fake_run)
        out = []
        async for ev in agent.run_turn(user, None, "test"):
            out.append(ev)
        return out

    # 1. Successful apply_cart_changes dry run must NOT be treated as a committed cart update
    async def do_dry_run_ok(tools):
        res = await tools.call(
            "apply_cart_changes",
            operations=[{"action": "add", "dish_id": dish_id, "quantity_to_add": 1}],
            expected_version=live_version,
            dry_run=True,
        )
        assert res["ok"] and res["applied"] is False

    ev1 = asyncio.run(run_with_action(do_dry_run_ok))
    err1 = [e for e in ev1 if e["type"] == "error"][-1]["message"].lower()
    assert "refresh and retry" in err1
    assert "cart or order was updated" not in err1
    assert "may have been applied" not in err1

    # 2. Failed apply_cart_changes dry run with CART_CHANGED must NOT be treated as uncertain mutation
    async def do_dry_run_stale(tools):
        res = await tools.call(
            "apply_cart_changes",
            operations=[{"action": "add", "dish_id": dish_id, "quantity_to_add": 1}],
            expected_version=live_version + 99,
            dry_run=True,
        )
        assert not res["ok"] and res["error"]["code"] == "CART_CHANGED"

    ev2 = asyncio.run(run_with_action(do_dry_run_stale))
    err2 = [e for e in ev2 if e["type"] == "error"][-1]["message"].lower()
    assert "refresh and retry" in err2
    assert "may have been applied" not in err2

    # 3. Uncertain CART_CHANGED on a real (non-dry-run) apply_cart_changes advises checking cart/orders
    async def do_real_batch_stale(tools):
        res = await tools.call(
            "apply_cart_changes",
            operations=[{"action": "add", "dish_id": dish_id, "quantity_to_add": 1}],
            expected_version=live_version + 99,
            dry_run=False,
        )
        assert not res["ok"] and res["error"]["code"] == "CART_CHANGED"

    ev3 = asyncio.run(run_with_action(do_real_batch_stale))
    err3 = [e for e in ev3 if e["type"] == "error"][-1]["message"].lower()
    assert "may have been applied" in err3
    assert "check your cart or orders" in err3
    assert "and retry" not in err3

    # 4. Uncertain INTERNAL_ERROR on place_order / cancel_order / cart tool advises checking cart/orders
    for tool_name in ("place_order", "cancel_order", "add_to_cart"):
        async def do_uncertain(tools, _name=tool_name):
            tools.record(_name, {}, {"ok": False, "error": {"code": "INTERNAL_ERROR", "message": "boom"}})

        ev4 = asyncio.run(run_with_action(do_uncertain))
        err4 = [e for e in ev4 if e["type"] == "error"][-1]["message"].lower()
        assert "may have been applied" in err4, (tool_name, err4)
        assert "check your cart or orders" in err4, (tool_name, err4)
        assert "and retry" not in err4, (tool_name, err4)

    # 5. Definitive non-mutating failure on a cart tool still advises refresh and retry
    async def do_definitive_refusal(tools):
        tools.record("add_to_cart", {"dish_id": dish_id}, {"ok": False, "error": {"code": "DISH_NOT_FOUND", "message": "missing"}})

    ev5 = asyncio.run(run_with_action(do_definitive_refusal))
    err5 = [e for e in ev5 if e["type"] == "error"][-1]["message"].lower()
    assert "refresh and retry" in err5
    assert "may have been applied" not in err5

    # 6. Committed non-dry-run apply_cart_changes (dry_run omitted -> False) still reports committed update
    async def do_real_batch_ok(tools):
        res = await tools.call(
            "apply_cart_changes",
            operations=[{"action": "add", "dish_id": dish_id, "quantity_to_add": 1}],
            expected_version=live_version,
        )
        assert res["ok"] and res["applied"] is True

    ev6 = asyncio.run(run_with_action(do_real_batch_ok))
    err6 = [e for e in ev6 if e["type"] == "error"][-1]["message"].lower()
    assert "cart or order was updated" in err6
    assert "check your cart or orders" in err6
    assert "and retry" not in err6


def test_r3_save_state_conflict_after_failed_commit_and_mid_turn_exceptions(server, monkeypatch):
    from app.genie.fsm_store import OptimisticConcurrencyError
    from app.genie.planner_rules import RulesPlanner

    user = _make_user(name="R3 Commit/Exception", budget=2000)
    _rid, dish_id = _find_dish_and_restaurant(user["id"])
    cart.add(user, dish_id, 1)

    def failing_save(*_args, **_kwargs):
        raise OptimisticConcurrencyError("conv_r3_commit", 0)

    monkeypatch.setenv("GENIE_PLANNER", "rules")
    monkeypatch.setattr(agent, "save_state", failing_save)

    async def run_with_action(action):
        async def fake_run(self, _message: str, _parsed):
            await action(self.tools)
            return "Done."

        monkeypatch.setattr(RulesPlanner, "run", fake_run)
        out = []
        async for ev in agent.run_turn(user, None, "test"):
            out.append(ev)
        return out

    # 1. Staged commit failing with real CART_CHANGED records apply_cart_changes(dry_run=False) in ledger
    async def do_commit_cart_changed(tools):
        staged = await tools.stage("add_to_cart", dish_id=dish_id, quantity=1)
        assert staged["ok"]
        cart.add(user, dish_id, 1)  # concurrent cart mutation bumps version before commit()
        committed = await tools.commit()
        assert not committed["ok"] and committed["error"]["code"] == "CART_CHANGED"

    ev1 = asyncio.run(run_with_action(do_commit_cart_changed))
    done1 = [e for e in ev1 if e["type"] == "done"][-1]
    assert any(
        e["name"] == "apply_cart_changes" and not e["ok"] and e["code"] == "CART_CHANGED" and e["args"].get("dry_run") is False
        for e in done1["ledger"]
    )
    err1 = [e for e in ev1 if e["type"] == "error"][-1]["message"].lower()
    assert "may have been applied" in err1
    assert "check your cart or orders" in err1
    assert "and retry" not in err1

    # 2. Staged commit failing with transport exception (INTERNAL_ERROR) advises checking cart/orders
    async def do_commit_internal_error(tools):
        staged = await tools.stage("add_to_cart", dish_id=dish_id, quantity=1)
        assert staged["ok"]
        orig_send = tools._send

        async def boom(name, args):
            if name == "apply_cart_changes" and args.get("dry_run") is False:
                raise RuntimeError("connection dropped after send")
            return await orig_send(name, args)

        tools._send = boom
        committed = await tools.commit()
        assert not committed["ok"] and committed["error"]["code"] == "INTERNAL_ERROR"

    ev2 = asyncio.run(run_with_action(do_commit_internal_error))
    done2 = [e for e in ev2 if e["type"] == "done"][-1]
    assert any(
        e["name"] == "apply_cart_changes" and not e["ok"] and e["code"] == "INTERNAL_ERROR" and e["args"].get("dry_run") is False
        for e in done2["ledger"]
    )
    err2 = [e for e in ev2 if e["type"] == "error"][-1]["message"].lower()
    assert "may have been applied" in err2
    assert "check your cart or orders" in err2
    assert "and retry" not in err2

    # 3. Staged commit failing with definitive OVER_BUDGET refusal still advises refresh and retry
    async def do_commit_over_budget(tools):
        staged = await tools.stage("add_to_cart", dish_id=dish_id, quantity=1)
        assert staged["ok"]
        tools.turn["max_total"] = 1  # below real cart total -> server refuses with OVER_BUDGET
        committed = await tools.commit()
        assert not committed["ok"] and committed["error"]["code"] == "OVER_BUDGET"

    ev3 = asyncio.run(run_with_action(do_commit_over_budget))
    done3 = [e for e in ev3 if e["type"] == "done"][-1]
    assert any(e["name"] == "apply_cart_changes" and not e["ok"] and e["code"] == "OVER_BUDGET" for e in done3["ledger"])
    err3 = [e for e in ev3 if e["type"] == "error"][-1]["message"].lower()
    assert "refresh and retry" in err3
    assert "may have been applied" not in err3

    # 4. Transport exception on direct place_order call is recorded in ledger and preserved across agent exception handler
    async def do_place_order_timeout(tools):
        orig_send = tools._send

        async def timeout_on_place(name, args):
            if name == "place_order":
                raise TimeoutError("read timed out")
            return await orig_send(name, args)

        tools._send = timeout_on_place
        await tools.call("place_order", confirmation_id="conf_dummy", _confirmed_by_user=True)

    ev4 = asyncio.run(run_with_action(do_place_order_timeout))
    done4 = [e for e in ev4 if e["type"] == "done"][-1]
    assert any(e["name"] == "place_order" and not e["ok"] and e["code"] == "INTERNAL_ERROR" for e in done4["ledger"])
    err4 = [e for e in ev4 if e["type"] == "error"][-1]["message"].lower()
    assert "may have been applied" in err4
    assert "check your cart or orders" in err4
    assert "and retry" not in err4

    # 5. Committed cart write followed by an exception before turn completion preserves ledger for conflict message
    async def do_clear_then_crash(tools):
        res = await tools.call("clear_cart")
        assert res["ok"]
        raise RuntimeError("late turn crash")

    ev5 = asyncio.run(run_with_action(do_clear_then_crash))
    done5 = [e for e in ev5 if e["type"] == "done"][-1]
    assert any(e["name"] == "clear_cart" and e["ok"] for e in done5["ledger"])
    err5 = [e for e in ev5 if e["type"] == "error"][-1]["message"].lower()
    assert "cart or order was updated" in err5
    assert "check your cart or orders" in err5
    assert "and retry" not in err5


def test_r1_normalize_args_unknown_tool_or_missing_session_does_not_bypass_validation(server):
    # Unknown tool name with live MCP session still passes raw args to the strict server, which rejects it.
    user = _make_user(name="R1 Unknown Tool", budget=2000)

    async def work():
        async def emit(_ev):
            pass

        state = {"pending": None, "constraints": {}, "history": [], "default_budget": 2000}
        async with mcp_tools.connect(user["id"], state, emit, "hi") as tools:
            await tools._ensure_tool_schemas()
            tool_args, ctx_args, err = tools._normalize_args("nonexistent_tool", {"user_id": "forged", "max_total": 100})
            assert err is None and ctx_args == {} and tool_args == {"user_id": "forged", "max_total": 100}
            res = await tools.call("nonexistent_tool", user_id="forged", max_total=100)
            assert not res["ok"] and res["error"]["code"] == "INVALID_ARGUMENTS"

        # With session=None, _normalize_args cannot strip or launder args, and call() fails loudly instead of succeeding.
        detached = mcp_tools.Tools(None, state, emit, "hi")  # type: ignore[arg-type]
        tool_args, ctx_args, err = detached._normalize_args("view_cart", {"user_id": "forged", "max_total": 100})
        assert err is None and ctx_args == {} and tool_args == {"user_id": "forged", "max_total": 100}
        with pytest.raises(AttributeError):
            await detached.call("view_cart", user_id="forged", max_total=100)

    asyncio.run(work())
