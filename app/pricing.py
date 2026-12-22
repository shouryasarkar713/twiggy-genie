"""Distance, ETA, fees and opening hours. Money is whole rupees."""
from __future__ import annotations

import math
import re
from datetime import datetime

from . import clock
from .config import settings

PLATFORM_FEE = 5
DELIVERY_BASE = 10
DELIVERY_PER_KM = 2
GST_PERCENT = 5


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat, dlng = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlng / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def travel_minutes(km: float) -> int:
    return math.ceil(km / settings.speed_kmph * 60)


def quote(lines: list[tuple[int, int, int]], km: float) -> dict:
    """lines = (unit price, quantity, prep minutes). ETA = longest prep + travel."""
    subtotal = sum(price * qty for price, qty, _ in lines)
    delivery = DELIVERY_BASE + round(DELIVERY_PER_KM * km)
    gst = (subtotal * GST_PERCENT + 50) // 100
    prep = max((p for _, _, p in lines), default=0)
    return {
        "subtotal": subtotal,
        "delivery_fee": delivery,
        "platform_fee": PLATFORM_FEE,
        "gst": gst,
        "total": subtotal + delivery + PLATFORM_FEE + gst,
        "prep_minutes": prep,
        "eta_minutes": prep + travel_minutes(km),
    }


_HHMM = re.compile(r"([01]\d|2[0-3]):[0-5]\d|24:00")


def now_local() -> datetime:
    return clock.now()


def is_open(is_open_flag: int, open_time: str, close_time: str, at: datetime | None = None) -> bool:
    """A restaurant takes orders only when it is not flagged closed AND the IST time is inside its
    hours. Missing, malformed or empty (open == close) hours mean closed."""
    if not is_open_flag:
        return False
    if not (_HHMM.fullmatch(open_time or "") and _HHMM.fullmatch(close_time or "")) or open_time == close_time:
        return False
    current = (at or now_local()).strftime("%H:%M")
    if open_time < close_time:
        return open_time <= current < close_time
    return current >= open_time or current < close_time  # crosses midnight
