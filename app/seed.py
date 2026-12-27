"""Load the supplied dataset. Strict: a malformed record aborts the whole load.

    python -m app.seed
"""
from __future__ import annotations

import json

from . import db
from .config import settings
from .errors import TwiggyError
from .services import users

VEG_TYPES = {"veg", "egg", "nonveg"}


def _load(name: str) -> list[dict]:
    return json.loads((settings.data_dir / name).read_text(encoding="utf-8"))


def seed() -> tuple[int, int]:
    db.migrate()
    with db.write() as conn:
        count = conn.execute("SELECT COUNT(*) FROM dishes").fetchone()[0]
        if count:
            return conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0], count
        restaurants, dishes = _load("restaurants.json"), _load("dishes.json")
        for r in restaurants:
            r.setdefault("is_open", False)  # unknown availability is closed
            if not isinstance(r["is_open"], bool):
                raise ValueError(f"{r['id']}: is_open must be a boolean")
            # Missing or malformed hours are stored empty, which pricing.is_open treats as closed.
            opens, separator, closes = str(r.get("open_hours") or "").partition("-")
            if not separator:
                opens = closes = ""
            conn.execute(
                "INSERT INTO restaurants VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (r["id"], r["name"], r["city"], r["cuisine"], r["description"], r["lat"], r["lng"],
                 r["rating"], opens, closes, int(r["is_open"]), r["price_band"]),
            )
        for d in dishes:
            # A missing allergen list or Jain flag must never be read as "safe".
            if d["veg_type"] not in VEG_TYPES or not isinstance(d["allergens"], list) or not isinstance(d["jain_friendly"], bool):
                raise ValueError(f"{d['id']}: invalid dietary data")
            conn.execute(
                "INSERT INTO dishes VALUES (?,?,?,?,?,?,?,?,?)",
                (d["id"], d["restaurant_id"], d["name"], d["veg_type"], int(d["jain_friendly"]),
                 d["spice_level"], d["price"], d["prep_minutes"], d["rating"]),
            )
            conn.executemany("INSERT INTO dish_allergens VALUES (?,?)", [(d["id"], a) for a in d["allergens"]])
    return len(restaurants), len(dishes)


def demo_account() -> None:
    """The shared test login from DEMO_LOGIN ("email:password"), made again whenever the database starts empty."""
    email, _, password = settings.demo_login.partition(":")
    if not email or len(password) < 8:
        return
    try:
        users.create_user(email=email, password=password, name="Demo user", diet="veg", allergens=["peanut"], budget=500, city="Bengaluru")
    except TwiggyError as error:
        if error.code != "EMAIL_TAKEN":
            raise


if __name__ == "__main__":
    r, d = seed()
    print(f"database ready at {settings.db_path}: {r} restaurants, {d} dishes")
