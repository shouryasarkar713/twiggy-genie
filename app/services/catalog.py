"""Restaurant discovery and menus, always from the point of view of one user (city, location, safety)."""
from __future__ import annotations

from .. import db, pricing, rules
from ..errors import TwiggyError


def load_dishes(conn, where: str, params: tuple) -> list[dict]:
    rows = conn.execute(f"SELECT d.* FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id WHERE {where} ORDER BY d.id", params).fetchall()
    allergens: dict[str, list[str]] = {}
    for row in conn.execute(
        f"SELECT a.dish_id, a.allergen FROM dish_allergens a JOIN dishes d ON d.id = a.dish_id "
        f"JOIN restaurants r ON r.id = d.restaurant_id WHERE {where}", params):
        allergens.setdefault(row["dish_id"], []).append(row["allergen"])
    return [{**dict(r), "jain_friendly": bool(r["jain_friendly"]), "allergens": sorted(allergens.get(r["id"], []))} for r in rows]


def get_dish(conn, dish_id: str) -> dict:
    found = load_dishes(conn, "d.id = ?", (dish_id,))
    if not found:
        raise TwiggyError("DISH_NOT_FOUND", f"No dish with id '{dish_id}'.", 404)
    return found[0]


def get_restaurant_row(conn, restaurant_id: str):
    row = conn.execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
    if not row:
        raise TwiggyError("RESTAURANT_NOT_FOUND", f"No restaurant with id '{restaurant_id}'.", 404)
    return row


def open_now(row) -> bool:
    return pricing.is_open(row["is_open"], row["open_time"], row["close_time"])


def distance_for(user: dict, row) -> float:
    return pricing.distance_km(user["lat"], user["lng"], row["lat"], row["lng"])


def restaurant_view(user: dict, row) -> dict:
    km = distance_for(user, row)
    return {
        "id": row["id"], "name": row["name"], "city": row["city"], "cuisine": row["cuisine"], "rating": row["rating"],
        "price_band": row["price_band"], "open_hours": f"{row['open_time']}-{row['close_time']}", "is_open": open_now(row),
        "distance_km": round(km, 2), "travel_minutes": pricing.travel_minutes(km),
    }


def dish_view(dish: dict, restrictions: rules.Restrictions, km: float) -> dict:
    reasons = rules.violations(dish, restrictions)
    quoted = pricing.quote([(dish["price"], 1, dish["prep_minutes"])], km)
    return {
        **{k: dish[k] for k in ("id", "restaurant_id", "name", "veg_type", "jain_friendly", "spice_level", "allergens", "price", "prep_minutes", "rating")},
        "eta_minutes": quoted["eta_minutes"], "total_for_one": quoted["total"], "safe_for_you": not reasons, "unsafe_reasons": reasons,
    }


SORTS = ("relevance", "rating", "eta", "price")


def _words(text: str) -> list[str]:
    return [w for w in "".join(c if c.isalnum() else " " for c in text.lower()).split()]


def search(user: dict, restrictions: rules.Restrictions, *, query: str = "", cuisine: str | None = None,
           veg_only: bool = False, max_price: int | None = None, min_rating: float | None = None,
           max_eta_minutes: int | None = None, dish_query: str = "", min_spice_level: int | None = None,
           max_spice_level: int | None = None, max_total: int | None = None, include_closed: bool = False,
           sort_by: str = "relevance", limit: int = 8, dishes_per_restaurant: int = 4, city: str | None = None) -> list[dict]:
    """Restaurants in the user's city. Dish filters keep only restaurants with at least one dish
    that is safe for the user and matches, and return those dishes."""
    city = city or user["city"]
    with db.read() as conn:
        rows = conn.execute("SELECT * FROM restaurants WHERE city = ? COLLATE NOCASE", (city,)).fetchall()
        menu: dict[str, list[dict]] = {}
        for dish in load_dishes(conn, "r.city = ? COLLATE NOCASE", (city,)):
            menu.setdefault(dish["restaurant_id"], []).append(dish)

    name_words, dish_words = _words(query), _words(dish_query)
    results = []
    for row in rows:
        view = restaurant_view(user, row)
        if not view["is_open"] and not include_closed:
            continue
        if cuisine and cuisine.lower() not in row["cuisine"].lower():
            continue
        if min_rating is not None and row["rating"] < min_rating:
            continue
        if veg_only and any(d["veg_type"] != "veg" for d in menu.get(row["id"], [])):
            continue
        if name_words and not all(w in f"{row['name']} {row['cuisine']}".lower() for w in name_words):
            continue
        km = distance_for(user, row)
        matches = []
        for dish in menu.get(row["id"], []):
            if rules.violations(dish, restrictions):
                continue
            item = dish_view(dish, restrictions, km)
            if dish_words and not all(w in dish["name"].lower() for w in dish_words):
                continue
            if min_spice_level is not None and dish["spice_level"] < min_spice_level:
                continue
            if max_spice_level is not None and dish["spice_level"] > max_spice_level:
                continue
            if max_price is not None and dish["price"] > max_price:
                continue
            if max_total is not None and item["total_for_one"] > max_total:
                continue
            if max_eta_minutes is not None and item["eta_minutes"] > max_eta_minutes:
                continue
            matches.append(item)
        if not matches:
            continue  # nothing this user may eat here
        matches.sort(key=lambda d: (-d["rating"], d["price"], d["id"]))
        seen: set[str] = set()
        unique = [d for d in matches if not (d["name"] in seen or seen.add(d["name"]))]
        if sort_by == "price":
            unique.sort(key=lambda d: (d["price"], -d["rating"]))
        elif sort_by == "eta":
            unique.sort(key=lambda d: (d["eta_minutes"], -d["rating"]))
        view["fastest_eta_minutes"] = min(d["eta_minutes"] for d in matches)
        view["cheapest_price"] = min(d["price"] for d in matches)
        view["matching_dish_count"] = len(unique)
        view["matching_dishes"] = unique[:max(1, min(dishes_per_restaurant, 25))]
        results.append(view)

    keys = {
        "rating": lambda r: (-r["rating"], r["fastest_eta_minutes"], r["id"]),
        "eta": lambda r: (r["fastest_eta_minutes"], -r["rating"], r["id"]),
        "price": lambda r: (r["cheapest_price"], -r["rating"], r["id"]),
        "relevance": lambda r: (not r["is_open"], -(r["rating"] - r["distance_km"] / 20), r["id"]),
    }
    results.sort(key=keys.get(sort_by, keys["relevance"]))
    return results[:max(1, min(limit, 50))]


def search_with_note(user: dict, restrictions: rules.Restrictions, filters: dict, **options) -> dict:
    """Search, and when nothing matches say which single filter is in the way, so an assistant
    changes that one instead of guessing. Diet and allergen restrictions are never suggested."""
    found = search(user, restrictions, **filters, **options)
    if found:
        return {"restaurants": found}
    blocking = []
    for name, value in filters.items():
        if value in (None, "", False):
            continue
        without = search(user, restrictions, **{**filters, name: False if name == "veg_only" else None if name not in ("query", "dish_query") else ""}, **options)
        if without:
            extra = f" (fastest then {min(r['fastest_eta_minutes'] for r in without)} min)" if name == "max_eta_minutes" else ""
            blocking.append(f"{name}={value}{extra}")
    note = ("Nothing matches. Removing any one of these would give results: " + "; ".join(blocking) + ". Tell the user before relaxing a limit they set."
            if blocking else "Nothing matches, and no single filter is the cause: no safe dish fits this request.")
    everything = rules.Restrictions("nonveg")
    open_now_count = len(search(user, everything, limit=50))
    unverifiable = [a for a in restrictions.allergens if a not in rules.TRACKED and a != "fish"]
    if unverifiable:
        note = (f"No dish can be verified free of {', '.join(unverifiable)} because the menu data does not record it. "
                "That is why nothing is offered.")
    elif filters.get("dish_query"):  # served here, but not to this user: say why
        served = search(user, everything, dish_query=filters["dish_query"], limit=50)
        reasons = sorted({reason for r in served for d in r["matching_dishes"] for reason in rules.violations(d, restrictions)})
        if served and reasons:
            note += f" '{filters['dish_query']}' is served here but not safe for this user: {'; '.join(reasons[:4])}."
    note += f" {open_now_count} restaurants in this city are open right now." if open_now_count else " No restaurant in this city is open right now."
    return {"restaurants": [], "note": note}


def menu(user: dict, restrictions: rules.Restrictions, restaurant_id: str, *, only_safe: bool = False,
         query: str = "", max_price: int | None = None) -> dict:
    with db.read() as conn:
        row = get_restaurant_row(conn, restaurant_id)
        dishes = load_dishes(conn, "r.id = ?", (restaurant_id,))
    km = distance_for(user, row)
    views = [dish_view(d, restrictions, km) for d in dishes]
    words = _words(query)
    views = [v for v in views if (not only_safe or v["safe_for_you"]) and (max_price is None or v["price"] <= max_price)
             and all(w in v["name"].lower() for w in words)]
    return {"restaurant": restaurant_view(user, row), "dishes": views}
