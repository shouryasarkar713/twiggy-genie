"""Who may use the Claude CLI on this computer: a browser or client on this computer, and nothing relayed.

The Host check stops a web page that rebinds its own name to 127.0.0.1; the forwarding check stops a proxy
on this machine from passing the outside world in as "local"."""
from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import Request

from .errors import TwiggyError

_LOOPBACK = {"127.0.0.1", "::1"}
_NAMES = {"localhost", "127.0.0.1", "::1"}
# headers a proxy or tunnel adds. One that adds none cannot be told apart from the browser here.
_RELAYED = ("x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "forwarded", "x-real-ip", "via", "cf-connecting-ip", "true-client-ip")


def is_local(request: Request) -> bool:
    if request.client is None or request.client.host not in _LOOPBACK:
        return False
    if any(h in request.headers for h in _RELAYED):
        return False
    try:
        if urlsplit(f"//{request.headers.get('host', '')}").hostname not in _NAMES:
            return False
        origin = request.headers.get("origin")
        return origin is None or urlsplit(origin).hostname in _NAMES
    except ValueError:  # an unparseable address is not this computer
        return False


def require_local(request: Request) -> None:
    if not is_local(request):
        raise TwiggyError("LOCAL_ONLY", "The Claude CLI runtime answers only the computer it runs on.", 403)
