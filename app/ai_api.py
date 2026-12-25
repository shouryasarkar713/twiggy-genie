"""REST routes for a user's own AI connections (/api/ai)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from .api import Body, current_user
from .config import DEFAULT_MODELS
from .errors import TwiggyError
from .genie.model_config import PROVIDERS, server_default
from .limits import limit_attempts
from .local_only import require_local
from .services import ai_connections as connections

router = APIRouter(prefix="/api/ai")


class Connection(Body):
    model: str = Field(default="", max_length=120, pattern=r"^[A-Za-z0-9._:/-]*$")
    api_key: str | None = Field(default=None, max_length=512)


class Choice(Body):
    provider: str | None = Field(default=None, max_length=30)


def _guard(request: Request, provider: str | None) -> None:
    if provider == "claude_cli":
        require_local(request)


@router.get("")
def overview(request: Request, user: dict = Depends(current_user)):
    default = server_default()
    return {"connections": connections.listing(user["id"]),
            "providers": [{"name": p, "default_model": DEFAULT_MODELS.get(p, "")} for p in PROVIDERS],
            "server_default": {"provider": default.provider, "model": default.model, "usable": default.problem() is None}}


@router.get("/claude")
def claude(request: Request, user: dict = Depends(current_user)):
    require_local(request)
    return connections.claude_status()


@router.put("/connections/{provider}")
def put(provider: str, body: Connection, request: Request, user: dict = Depends(current_user)):
    limit_attempts(f"ai-save:{user['id']}", 30, window=3600)
    _guard(request, provider)
    connections.save(user["id"], provider, body.model, body.api_key)
    return {"connections": connections.listing(user["id"])}


@router.post("/connections/{provider}/test")
async def test(provider: str, request: Request, user: dict = Depends(current_user)):
    limit_attempts(f"ai-test:{user['id']}", 10, window=600)
    _guard(request, provider)
    config = await asyncio.to_thread(connections.config_for, user["id"], provider)
    return await connections.test(config)


@router.put("/active")
def activate(body: Choice, request: Request, user: dict = Depends(current_user)):
    _guard(request, body.provider)
    connections.activate(user["id"], body.provider)
    return {"connections": connections.listing(user["id"])}


@router.delete("/connections/{provider}")
def delete(provider: str, user: dict = Depends(current_user)):
    connections.remove(user["id"], provider)
    return {"connections": connections.listing(user["id"])}
