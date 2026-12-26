"""Twiggy's MCP tools over stdio, for assistants that start a local program instead of calling a URL.

It only relays: every call goes to the running application's /mcp with your own token, so the same checks and
confirmations apply as everywhere else.

    TWIGGY_TOKEN=<token from the Account page> python -m app.mcp_stdio
"""
from __future__ import annotations

import asyncio
import os
import sys

import httpx
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server


async def serve(url: str, token: str) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(headers=headers, timeout=30, limits=httpx.Limits(max_keepalive_connections=0)) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, _):
            async with ClientSession(read, write) as upstream:
                await upstream.initialize()
                relay: Server = Server("twiggy")

                @relay.list_tools()
                async def list_tools() -> list[types.Tool]:
                    return (await upstream.list_tools()).tools

                @relay.call_tool(validate_input=False)  # the application validates
                async def call_tool(name: str, arguments: dict):
                    return await upstream.call_tool(name, arguments)

                async with stdio_server() as (stdin, stdout):
                    await relay.run(stdin, stdout, relay.create_initialization_options())


def main() -> int:
    token = os.environ.get("TWIGGY_TOKEN", "").strip()
    if not token:
        print("Set TWIGGY_TOKEN to the token from Twiggy's Account page.", file=sys.stderr)
        return 2
    asyncio.run(serve(os.environ.get("TWIGGY_URL", "http://127.0.0.1:8000/mcp"), token))
    return 0


if __name__ == "__main__":
    sys.exit(main())
