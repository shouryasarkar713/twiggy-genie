"""Current weather for a city, from Open-Meteo (no key; free for non-commercial use).

Only a city's centre coordinates are sent, never a user's address. Answers are cached for ten
minutes and failures for one. When there is no real reading this returns None: nothing is guessed."""
from __future__ import annotations

import logging
import re
import threading
import time

import httpx

from ..config import env

log = logging.getLogger("twiggy.weather")
DEFAULT_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_SECONDS, FAILURE_SECONDS = 600, 60
_cache: dict[tuple, tuple[float, dict | None]] = {}
_lock = threading.Lock()

# WMO weather interpretation codes that mean water is falling
_WET = {*range(51, 68), *range(80, 83), *range(95, 100)}


def enabled() -> bool:
    return env("WEATHER_ENABLED", "1") != "0"


def classify(temperature_c: float, precipitation_mm: float, weather_code: int) -> str:
    if precipitation_mm > 0 or weather_code in _WET:
        return "rainy"
    if temperature_c >= 30:
        return "hot"
    if temperature_c <= 20:
        return "cool"
    return "pleasant"


def current(lat: float, lng: float) -> dict | None:
    if not enabled():
        return None
    url = env("WEATHER_URL", DEFAULT_URL)
    key = (url, round(lat, 2), round(lng, 2))
    now = time.monotonic()
    with _lock:
        if key in _cache and _cache[key][0] > now:
            return _cache[key][1]
    try:
        response = httpx.get(url, params={"latitude": key[1], "longitude": key[2], "current": "temperature_2m,precipitation,weather_code",
                                          "timezone": "auto"}, timeout=float(env("WEATHER_TIMEOUT_SECONDS", "3")))
        response.raise_for_status()
        data = response.json()["current"]
        temperature, rain, code = float(data["temperature_2m"]), float(data["precipitation"]), int(data["weather_code"])
        if not (-90 <= temperature <= 60 and 0 <= rain <= 2000):  # also refuses nan and infinity
            raise ValueError("implausible reading")
        observed = str(data.get("time", ""))[:16]
        result = {"temperature_c": temperature, "precipitation_mm": rain, "condition": classify(temperature, rain, code),
                  "observed_at": observed if re.fullmatch(r"[0-9T:\-]*", observed) else "", "source": "Open-Meteo"}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError) as error:
        log.warning("weather unavailable: %s", type(error).__name__)
        result = None
    with _lock:
        _cache[key] = (now + (CACHE_SECONDS if result else FAILURE_SECONDS), result)
    return result
