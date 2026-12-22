import asyncio
import json
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

DATA = Path(__file__).resolve().parent.parent / "data"
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}
DISHES = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))


def dish(city="Bengaluru", is_open=True, **wanted) -> dict:
    """First dish in a city matching predicates: field=value, or field=callable."""
    for d in DISHES:
        r = RESTAURANTS[d["restaurant_id"]]
        if r["city"] != city or r["is_open"] != is_open or r["open_hours"] != "10:00-23:00":
            continue
        if all(v(d[k]) if callable(v) else d[k] == v for k, v in wanted.items()):
            return d
    raise LookupError(wanted)


def mcp(client, calls):
    """Run `calls(session)` with a real MCP client over Streamable HTTP."""
    async def main():
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {client.token}"}, timeout=60) as http:
            async with streamable_http_client(f"{client.base}/mcp", http_client=http) as (r, w, _):
                async with ClientSession(r, w) as session:
                    await session.initialize()
                    return await calls(session)

    return asyncio.run(main())


def call(client, name, **args) -> dict:
    async def one(session):
        return (await session.call_tool(name, args)).structuredContent

    return mcp(client, one)
