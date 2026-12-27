"""Application factory: REST API, MCP endpoint, Genie chat and the web page in one process."""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.routing import Route

from . import ai_api, api, db, group_api, preflight, seed, voice_api
from .config import ROOT, settings
from .errors import TwiggyError
from .genie import agent, orchestrator, telemetry
from .genie.model_config import server_default
from .limits import BodyLimit, client_ip, limit_attempts
from .local_only import is_local
from .mcp_server import MCPEndpoint, build_mcp
from .services import ai_connections, group_orders, idempotency, orders, users

WEB = ROOT / "web"
log = logging.getLogger("twiggy")


class Chat(api.TextOnly):
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{8,64}$")


async def _quietly(what: str, job) -> None:
    """Housekeeping jobs fail alone: a retention error must not stop the order simulation."""
    try:
        await asyncio.to_thread(job)
    except Exception:
        log.exception("%s failed", what)


def _prune_keys() -> None:
    for _ in range(100):  # bounded batches, each its own short transaction
        if idempotency.prune() < 500:
            return


async def _simulate():
    last_prune: float | None = None
    while True:
        await _quietly("order simulation", orders.tick)
        await _quietly("group purge", group_orders.purge)
        now = asyncio.get_running_loop().time()
        if last_prune is None or now - last_prune >= 3600.0:
            last_prune = now
            await _quietly("telemetry retention", telemetry.prune_all)
            await _quietly("idempotency retention", _prune_keys)
        await asyncio.sleep(1)


def create_app() -> FastAPI:
    mcp = build_mcp()
    endpoint = MCPEndpoint(mcp)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if found := preflight.problems():  # also for a server started some other way than `python -m app`
            raise RuntimeError("Twiggy will not start: " + " ".join(found))
        for line in preflight.warnings():
            log.warning(line)
        if settings.hosted:
            await asyncio.to_thread(preflight.hold_the_database)
        await asyncio.to_thread(seed.seed)
        await asyncio.to_thread(seed.demo_account)
        settings.jwt_secret  # fail at startup, not on the first request, if misconfigured
        async with mcp.session_manager.run():
            simulator = asyncio.create_task(_simulate())
            try:
                yield
            finally:
                simulator.cancel()
                await telemetry.drain()

    # the generated API pages are for development
    pages = {"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.hosted else {}
    app = FastAPI(title="Twiggy Commerce API", version="2.0.0", lifespan=lifespan, **pages)

    @app.exception_handler(TwiggyError)
    async def refused(request: Request, error: TwiggyError):
        headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else None
        return JSONResponse({"error": error.to_dict()}, status_code=error.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError):
        issues = [{"field": ".".join(str(x) for x in e["loc"][1:]), "problem": e["msg"]} for e in error.errors()]
        return JSONResponse({"error": {"code": "INVALID_REQUEST", "message": "Request validation failed.", "details": {"issues": issues}}}, 422)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if settings.hosted:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        if request.url.path in ("/", "/group") or request.url.path.startswith("/web"):
            response.headers["Cache-Control"] = "no-cache"  # always revalidate, so a page never runs old scripts
            response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response

    app.add_middleware(BodyLimit)
    app.include_router(api.router)
    app.include_router(group_api.router)
    app.include_router(voice_api.router)
    app.include_router(ai_api.router)

    @app.get("/api/genie/status")
    def status(request: Request):
        config, problem = server_default(), None
        token = request.headers.get("authorization", "").partition(" ")[2].strip()
        if token:  # a signed-in page is told about that user's own choice
            try:
                config = ai_connections.config_for(users.user_from_token(token)["id"])
            except TwiggyError as error:
                problem = error.message
        mode = "unavailable" if problem else agent.planner_name(config)
        return {"planner": mode, "provider": config.provider if mode == "llm" else None,
                "model": config.model if mode == "llm" else None, "source": config.source,
                "problem": problem or (config.problem() if mode == "unavailable" else None)}

    @app.post("/api/genie/chat")
    async def chat(body: Chat, request: Request, user: dict = Depends(api.current_user)):
        limit_attempts(f"chat:{user['id']}", settings.chat_per_user_per_minute)
        async def stream():
            engine = orchestrator if settings.fsm_enabled else agent
            async for event in engine.run_turn(user, body.conversation_id, body.message, client_ip(request), is_local(request)):
                if event["type"] == "done":
                    telemetry.note_turn(user["id"], event["conversation_id"], event)
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/health")
    def health():
        """The process answers. It says nothing about the database: see /ready."""
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        """The database can be read, has its data and is on this version's schema."""
        try:
            with db.read() as conn:
                applied = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
                stocked = conn.execute("SELECT 1 FROM dishes LIMIT 1").fetchone() is not None
            waiting = [n for n in db.migration_names() if n not in applied]
            state = "ready" if stocked and not waiting else "not ready"
            return JSONResponse({"status": state, "migrations": {"applied": len(applied), "waiting": waiting}}, 200 if state == "ready" else 503)
        except Exception:
            log.exception("readiness check failed")
            return JSONResponse({"status": "not ready"}, 503)

    app.router.routes.append(Route("/mcp", endpoint=endpoint, methods=["GET", "POST", "DELETE"]))

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB / "index.html")

    @app.get("/group", include_in_schema=False)
    def group_page():
        return FileResponse(WEB / "group.html")

    app.mount("/web", StaticFiles(directory=WEB), name="web")
    return app


app = create_app()
