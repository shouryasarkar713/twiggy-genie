"""Sliding-window limits, per process, and the caller's address behind a proxy."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from .config import settings
from .errors import TwiggyError

_attempts: dict[str, deque] = defaultdict(deque)


def limit_attempts(key: str, maximum: int = 10, window: int = 60) -> None:
    now = time.monotonic()
    if len(_attempts) > 10_000:  # forget callers not seen for an hour, the longest window used
        for stale in [k for k, seen in _attempts.items() if not seen or now - seen[-1] > 3600]:
            del _attempts[stale]
    bucket = _attempts[key]
    while bucket and now - bucket[0] > window:
        bucket.popleft()
    if len(bucket) >= maximum:
        raise TwiggyError("RATE_LIMITED", "Too many requests. Wait a little.", 429)
    bucket.append(now)


def client_ip(request) -> str:
    """X-Forwarded-For is read only from the right, and only for as many hops as we trust: anything
    further left was written by the caller."""
    hops = settings.trusted_proxy_hops
    if hops:
        chain = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if len(chain) >= hops:
            return chain[-hops]
    return request.client.host if request.client else "?"


class BodyLimit:
    """Refuse request bodies over `maximum` bytes, with or without a Content-Length."""

    # audio is the one large upload
    LARGER = {"/api/voice/transcribe": 2_000_000}

    def __init__(self, app, maximum: int = 64 * 1024):
        self.app, self.maximum = app, maximum

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH", "DELETE"):
            return await self.app(scope, receive, send)
        body, message = b"", {"more_body": True}
        while message.get("more_body"):
            message = await receive()
            if message["type"] != "http.request":
                return
            body += message.get("body", b"")
            if len(body) > self.LARGER.get(scope["path"], self.maximum):
                await send({"type": "http.response.start", "status": 413, "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": b'{"error":{"code":"TOO_LARGE","message":"Request body too large."}}'})
                return
        replayed = False

        async def replay():
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)
