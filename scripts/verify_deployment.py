"""Check a running Twiggy (local, container or deployed) from outside, with the official MCP client.

    python scripts/verify_deployment.py https://your-app.example.com
    python scripts/verify_deployment.py URL --save state.json   # before a restart
    python scripts/verify_deployment.py URL --check state.json  # after it: the data must still be there

Creates throwaway evaluation users and one order, which it cancels. Exit code 1 if a check fails.
Ordering needs a restaurant open now (IST); the script says so if there is none."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

REQUIRED = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order"}
failed: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}{'  (' + detail + ')' if detail and not ok else ''}")
    if not ok:
        failed.append(name)


def token(base: str, **profile) -> str:
    body = {"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 1500, **profile}
    answer = httpx.post(f"{base}/api/eval/token", json=body, timeout=60)
    if answer.status_code == 404:  # switched off, as it should be in production: sign up like anyone else
        body |= {"email": f"check-{uuid.uuid4().hex}@example.invalid", "password": uuid.uuid4().hex, "name": "Deployment check"}
        answer = httpx.post(f"{base}/api/auth/register", json=body, timeout=60)
    return answer.raise_for_status().json()["token"]


def key() -> str:
    return "check-" + uuid.uuid4().hex


async def with_session(base: str, bearer: str, work):
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {bearer}"}, timeout=60) as http:
        async with streamable_http_client(f"{base}/mcp", http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()

                async def call(tool: str, **args) -> dict:
                    result = await session.call_tool(tool, args)
                    return result.structuredContent or {"ok": False, "error": {"code": "INVALID_ARGUMENTS"}}

                return await work(session, call)


def code(result: dict) -> str:
    return "ok" if result.get("ok") else result["error"]["code"]


async def flow(base: str, save: str | None) -> None:
    check("health", httpx.get(f"{base}/health", timeout=60).status_code == 200)
    check("ready", httpx.get(f"{base}/ready", timeout=30).status_code == 200)
    status = httpx.get(f"{base}/api/genie/status", timeout=30).json()
    print(f"      Genie planner: {status['planner']} {status.get('model') or status.get('problem') or ''}")
    for bad in ("", "Bearer forged.token.value"):
        response = httpx.post(f"{base}/mcp", headers={"Authorization": bad} if bad else {}, json={}, timeout=30)
        check(f"MCP refuses {'a forged' if bad else 'a missing'} token", response.status_code == 401, str(response.status_code))
    mine, other = token(base), token(base)

    async def main(session, call):
        tools = (await session.list_tools()).tools
        check("eight required tools listed", REQUIRED <= {t.name for t in tools})
        check("every tool has input and output schemas", all(t.inputSchema and t.outputSchema for t in tools))
        found = await call("search_restaurants", max_total=600, limit=5)
        if not found.get("restaurants"):
            check("a restaurant is open to order from", False, "none open now; check the time in IST")
            return None
        restaurant = found["restaurants"][0]
        dish = restaurant["matching_dishes"][0]
        check("search_restaurants", True)
        menu = await call("get_menu", restaurant_id=restaurant["id"])
        check("get_menu", menu.get("ok") and len(menu["dishes"]) > 0, code(menu))
        unsafe = next((d for d in menu["dishes"] if "peanut" in d["allergens"] or d["veg_type"] != "veg"), None)
        if unsafe:
            refused = await call("add_to_cart", dish_id=unsafe["id"], idempotency_key=key())
            check("allergen or diet violating dish is refused", code(refused) == "UNSAFE_DISH", code(refused))
        adding = {"dish_id": dish["id"], "idempotency_key": key()}
        added, repeated = await call("add_to_cart", **adding), await call("add_to_cart", **adding)
        check("add_to_cart", added.get("ok"), code(added))
        check("the same key does not add twice", repeated.get("replayed") and repeated["cart"]["items"][0]["quantity"] == 1, code(repeated))
        cart = await call("view_cart")
        check("view_cart", cart.get("ok") and cart["cart"]["total"] > 0, code(cart))
        fake = await call("place_order", confirmation_id="cnf_made_up", idempotency_key=key())
        check("place_order without a preview is refused", code(fake) == "INVALID_CONFIRMATION", code(fake))
        preview = await call("preview_order")
        check("preview_order", preview.get("ok"), code(preview))
        confirmation = preview["preview"]["confirmation_id"]

        async def steal(_, their_call):
            return await their_call("place_order", confirmation_id=confirmation, idempotency_key=key())

        stolen = await with_session(base, other, steal)
        check("another user cannot use my confirmation id", code(stolen) == "INVALID_CONFIRMATION", code(stolen))
        placed = await call("place_order", confirmation_id=confirmation, idempotency_key=key())
        check("place_order", placed.get("ok"), code(placed))
        order_id = placed["order"]["id"]
        replay = await call("place_order", confirmation_id=confirmation, idempotency_key=key())
        check("confirmation id cannot be reused", code(replay) == "CONFIRMATION_ALREADY_USED", code(replay))

        async def peek(_, their_call):
            return await their_call("track_order", order_id=order_id)

        check("another user cannot see my order", code(await with_session(base, other, peek)) == "ORDER_NOT_FOUND")
        tracked = await call("track_order", order_id=order_id)
        check("track_order", tracked.get("ok") and tracked["order"]["timeline"], code(tracked))
        cancelled = await call("cancel_order", order_id=order_id, idempotency_key=key())
        check("cancel_order", cancelled.get("ok") and cancelled["order"]["status"] == "CANCELLED", code(cancelled))
        return order_id

    order_id = await with_session(base, mine, main)
    headers = {"Authorization": f"Bearer {mine}"}
    check("REST profile with the same token", httpx.get(f"{base}/api/me", headers=headers, timeout=30).status_code == 200)
    check("web page is served", "Twiggy" in httpx.get(base + "/", timeout=30).text)
    if save and order_id:
        httpx.post(f"{base}/api/cart/items", headers=headers | {"Idempotency-Key": key()}, timeout=30,
                   json={"dish_id": httpx.get(f"{base}/api/orders/{order_id}", headers=headers).json()["items"][0]["dish_id"]})
        cart = httpx.get(f"{base}/api/cart", headers=headers, timeout=30).json()["items"]
        Path(save).write_text(json.dumps({"token": mine, "order_id": order_id, "cart": [i["dish_id"] for i in cart]}))


def after_restart(base: str, state_file: str) -> None:
    state = json.loads(Path(state_file).read_text())
    headers = {"Authorization": f"Bearer {state['token']}"}
    check("user still exists and the token still works", httpx.get(f"{base}/api/me", headers=headers, timeout=60).status_code == 200)
    order = httpx.get(f"{base}/api/orders/{state['order_id']}", headers=headers, timeout=30)
    check("order survived the restart", order.status_code == 200 and order.json()["status"] == "CANCELLED", str(order.status_code))
    cart = httpx.get(f"{base}/api/cart", headers=headers, timeout=30).json().get("items", [])
    check("cart survived the restart", [i["dish_id"] for i in cart] == state["cart"] and bool(cart))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--save")
    parser.add_argument("--check")
    args = parser.parse_args()
    url = args.url.rstrip("/")
    if args.check:
        after_restart(url, args.check)
    else:
        asyncio.run(flow(url, args.save))
    print(f"\n{len(failed)} failed check(s)")
    sys.exit(1 if failed else 0)
