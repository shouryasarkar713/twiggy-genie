"""Accounts, profiles, password hashing and bearer tokens. REST, MCP and Genie all use these."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from datetime import datetime, timezone

import jwt

from .. import db, rules
from ..config import settings
from ..errors import TwiggyError


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    _, salt, digest = stored.split("$")
    candidate = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(candidate, base64.b64decode(digest))


ISSUER = AUDIENCE = "twiggy"
_DUMMY_HASH = hash_password("timing-equaliser")


def issue_token(user_id: str) -> str:
    now = int(time.time())
    return jwt.encode({"sub": user_id, "iat": now, "exp": now + settings.jwt_ttl_seconds, "aud": AUDIENCE, "iss": ISSUER},
                      settings.jwt_secret, algorithm="HS256")


def user_from_token(token: str | None) -> dict:
    unauthorized = TwiggyError("UNAUTHORIZED", "A valid bearer token is required.", 401)
    if not token:
        raise unauthorized
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER,
                            options={"require": ["exp", "iat", "sub", "aud", "iss"]})
    except jwt.PyJWTError:
        raise unauthorized from None
    user = get_user(claims["sub"])
    if not user:
        raise unauthorized
    return user


def public(row) -> dict:
    user = dict(row)
    user.pop("password_hash", None)
    user["allergens"] = json.loads(user["allergens"])
    return user


def get_user(user_id: str) -> dict | None:
    with db.read() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return public(row) if row else None


def restrictions_of(user: dict) -> rules.Restrictions:
    return rules.Restrictions(user["diet"], tuple(user["allergens"]))


def cities(conn) -> dict[str, tuple[float, float]]:
    """City -> centroid of its restaurants: the documented default delivery location."""
    rows = conn.execute("SELECT city, AVG(lat) a, AVG(lng) b FROM restaurants GROUP BY city")
    return {r["city"]: (round(r["a"], 5), round(r["b"], 5)) for r in rows}


_CITY_ALIASES = {"bangalore": "bengaluru", "bombay": "mumbai", "new delhi": "delhi", "madras": "chennai", "poona": "pune"}


def resolve_city(conn, name: str) -> tuple[str, float, float]:
    known = cities(conn)
    wanted = _CITY_ALIASES.get(name.strip().lower(), name.strip().lower())
    for city, (lat, lng) in known.items():
        if city.lower() == wanted:
            return city, lat, lng
    raise TwiggyError("UNKNOWN_CITY", f"Twiggy does not serve '{name}'. Cities: {', '.join(sorted(known))}.", 422)


def _check_diet(diet: str) -> str:
    value = str(diet).strip().lower().replace("-", "").replace("_", "")
    if value not in rules.DIETS:
        raise TwiggyError("INVALID_DIET", f"diet must be one of {', '.join(rules.DIETS)}.", 422)
    return value


def _check_budget(budget) -> int:
    value = int(budget)
    if not 0 <= value <= 1_000_000:
        raise TwiggyError("INVALID_BUDGET", "budget must be between 0 and 1000000 rupees.", 422)
    return value


def _allergen_list(values) -> str:
    found = rules.normalize_allergens(values)
    if len(found) > 30 or any(len(x) > 40 for x in found):
        raise TwiggyError("INVALID_ALLERGENS", "List up to 20 allergies, each at most 40 characters.", 422)
    return json.dumps(found)


def create_user(*, email: str | None, password: str | None, name: str, diet: str, allergens, budget: int,
                city: str, address: str | None = None, lat: float | None = None, lng: float | None = None) -> dict:
    user_id = "u_" + uuid.uuid4().hex
    email = (email or f"eval-{user_id}@eval.invalid").strip().lower()
    with db.write() as conn:
        city, city_lat, city_lng = resolve_city(conn, city)
        if (lat is None) != (lng is None):
            raise TwiggyError("INVALID_ADDRESS", "Provide both lat and lng, or neither.", 422)
        if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise TwiggyError("EMAIL_TAKEN", "An account with this email already exists.", 409)
        conn.execute(
            "INSERT INTO users VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (user_id, email, hash_password(password) if password else None, name.strip()[:80] or "Twiggy user",
             _check_diet(diet), _allergen_list(allergens), _check_budget(budget), city,
             (address or f"{city} city centre").strip()[:200], lat if lat is not None else city_lat,
             lng if lng is not None else city_lng, datetime.now(timezone.utc).isoformat()),
        )
    return get_user(user_id)


def authenticate(email: str, password: str) -> dict:
    with db.read() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
    ok = verify_password(password, row["password_hash"] if row and row["password_hash"] else _DUMMY_HASH)
    if not row or not ok:
        raise TwiggyError("BAD_CREDENTIALS", "Email or password is incorrect.", 401)
    return public(row)


def update_profile(user_id: str, changes: dict) -> dict:
    with db.write() as conn:
        sets: dict = {}
        if changes.get("name") is not None:
            sets["name"] = str(changes["name"]).strip()[:80]
        if changes.get("diet") is not None:
            sets["diet"] = _check_diet(changes["diet"])
        if changes.get("allergens") is not None:
            sets["allergens"] = _allergen_list(changes["allergens"])
        if changes.get("budget") is not None:
            sets["default_budget"] = _check_budget(changes["budget"])
        if changes.get("city") is not None:
            sets["city"], sets["lat"], sets["lng"] = resolve_city(conn, changes["city"])
            sets["address"] = f"{sets['city']} city centre"
        if changes.get("address") is not None:
            sets["address"] = str(changes["address"]).strip()[:200]
        if changes.get("lat") is not None and changes.get("lng") is not None:
            sets["lat"], sets["lng"] = float(changes["lat"]), float(changes["lng"])
        if sets:
            conn.execute(f"UPDATE users SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), user_id))
    return get_user(user_id)
