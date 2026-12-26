"""What to eat now: real, orderable dishes ranked by time of day, weather and the user's history.

Candidates come from the same search as everything else, so they are open, in the user's city,
safe for their diet and allergies and within budget. Meal and weather suitability come from
app/dish_tags.json. Ranking is deterministic and every suggestion says why. Nothing here touches
a cart."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import clock, db, rules
from . import catalog, orders, weather
from .users import cities

TAGS_FILE = Path(__file__).resolve().parent.parent / "dish_tags.json"
# Every city in the dataset is in India; an unknown one falls back to Indian Standard Time.
CITY_TIMEZONES = {c: "Asia/Kolkata" for c in ("Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune")}
# (first minute of the day, period)
PERIODS = ((0, "late_night"), (6 * 60, "breakfast"), (11 * 60, "lunch"), (15 * 60, "afternoon_snack"), (17 * 60, "evening_snack"),
           (19 * 60, "dinner"), (23 * 60, "late_night"))
WEATHER_REASONS = {"rainy": "warming food for a rainy spell", "cool": "warming food for cool weather",
                   "hot": "a lighter, cooling choice for the heat"}


@lru_cache(maxsize=1)
def tags() -> dict:
    return json.loads(TAGS_FILE.read_text(encoding="utf-8"))


def meal_period(at) -> str:
    minute = at.hour * 60 + at.minute
    return [name for start, name in PERIODS if start <= minute][-1]


def _base(name: str) -> str:
    return re.sub(r" \((Combo|Large|Regular|Special)\)$", "", name)


def suggest(user: dict, restrictions: rules.Restrictions, *, max_total: int | None = None, limit: int = 6) -> dict:
    timezone = CITY_TIMEZONES.get(user["city"], "Asia/Kolkata")
    local = clock.now().astimezone(ZoneInfo(timezone))
    period = meal_period(local)
    with db.read() as conn:
        lat, lng = cities(conn).get(user["city"], (None, None))
    reading = weather.current(lat, lng) if lat is not None else None
    condition = reading and reading["condition"]
    past = {_base(i["name"]) for o in orders.history(user, 20) if o["status"] != "CANCELLED" for i in o["items"]}
    budget = min(x for x in (max_total, user["default_budget"]) if x is not None)

    scored = []
    for restaurant in catalog.search(user, restrictions, max_total=budget, limit=50, dishes_per_restaurant=25):
        for dish in restaurant["matching_dishes"]:
            name = _base(dish["name"])
            tag = tags().get(name) or tags().get(dish["name"])
            if not tag or period not in tag["meals"]:
                continue
            reasons = [f"suits {period.replace('_', ' ')}"]
            score = 3.0 + dish["rating"] / 5 + restaurant["rating"] / 5 - dish["eta_minutes"] / 200
            if condition in tag["weather"]:
                score += 2
                reasons.append(WEATHER_REASONS[condition])
            if name in past:
                score += 1.5
                reasons.append("you have ordered it before")
            reasons.append(f"₹{dish['total_for_one']} all in, within your ₹{budget}")
            scored.append((-score, dish["total_for_one"], dish["id"], {
                **{k: dish[k] for k in ("name", "price", "total_for_one", "eta_minutes", "allergens", "veg_type", "jain_friendly", "spice_level", "rating")},
                "dish_id": dish["id"], "id": dish["id"], "restaurant_id": restaurant["id"], "restaurant_name": restaurant["name"],
                "reasons": reasons,
            }))
    seen_dishes, per_restaurant, chosen = set(), {}, []
    for *_, item in sorted(scored, key=lambda s: s[:3]):
        if _base(item["name"]) in seen_dishes or per_restaurant.get(item["restaurant_id"], 0) >= 2:
            continue
        seen_dishes.add(_base(item["name"]))
        per_restaurant[item["restaurant_id"]] = per_restaurant.get(item["restaurant_id"], 0) + 1
        chosen.append(item)
        if len(chosen) >= max(1, min(limit, 10)):
            break
    note = None if chosen else "No open restaurant has something for this time of day that is safe for you and within budget."
    return {"period": period, "local_time": local.strftime("%H:%M"), "timezone": timezone, "city": user["city"],
            "weather": reading, "suggestions": chosen, "note": note}
