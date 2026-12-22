"""The one source of "now" for availability checks, in Indian Standard Time.

Tests override it in-process. TWIGGY_NOW freezes it for demos and evaluations and is ignored
when TWIGGY_ENV=production. No request parameter can change it."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

from .config import env, settings

IST = ZoneInfo("Asia/Kolkata")
_override: datetime | None = None


def _ist(value: datetime) -> datetime:
    return value.astimezone(IST) if value.tzinfo else value.replace(tzinfo=IST)


def now() -> datetime:
    if _override is not None:
        return _override
    frozen = env("TWIGGY_NOW")
    if frozen and settings.environment != "production":
        return _ist(datetime.fromisoformat(frozen))
    return datetime.now(IST)


@contextmanager
def at(value: datetime | str):
    """Pin the clock inside a with block (tests)."""
    global _override
    previous = _override
    _override = _ist(datetime.fromisoformat(value) if isinstance(value, str) else value)
    try:
        yield
    finally:
        _override = previous
