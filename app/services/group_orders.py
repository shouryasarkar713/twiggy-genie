"""Shared-link group orders.

One host, one restaurant. Friends join with an invitation token and get their own participant
token; they need no Twiggy account. Every dish is checked against the diet and allergies of
everyone who will eat it, on every change and again at preview and confirmation. The host
closes the group, previews, and confirms; the result is an ordinary order on the host's account.

Secrets: invitation and participant tokens are random, shown once, and stored only as hashes.

Guest access ends a retention period after the order is placed, or after the group's expiry time if it was never
placed. Their token is then revoked and their diet, allergies and limit are erased. The host's account access and
order history are not affected."""
from __future__ import annotations

import functools
import hashlib
import json
import math
import secrets
import time
import unicodedata
import uuid

from .. import db, pricing, rules
from ..config import env, settings
from ..errors import TwiggyError
from . import catalog, orders, users

MAX_MEMBERS = 20
MAX_QUANTITY = 20
LIVE = ("OPEN", "CLOSED")


def ttl_seconds() -> int:
    return int(env("GROUP_TTL_SECONDS", str(4 * 3600)))


def retention_seconds() -> int:
    return max(0, int(env("GROUP_RETENTION_SECONDS", str(24 * 3600))))


def purge() -> int:
    """Revoke the tokens and erase the profile of every guest whose retention period is over. Returns how many."""
    with db.write() as conn:
        return conn.execute(
            "UPDATE group_members SET token_hash = NULL, allergens = '[]', diet = 'nonveg', budget_limit = NULL "
            "WHERE user_id IS NULL AND (token_hash IS NOT NULL OR allergens != '[]' OR diet != 'nonveg' OR budget_limit IS NOT NULL) "
            "AND group_id IN (SELECT g.id FROM group_sessions g LEFT JOIN orders o ON o.id = g.order_id "
            "WHERE COALESCE(o.placed_at, g.expires_at) + ? < ?)", (retention_seconds(), time.time())).rowcount


def _purging(function):
    """Every entry point a guest can reach applies the retention rule first, whatever the background loop is doing."""
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        purge()
        return function(*args, **kwargs)
    return wrapper


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _not_found() -> TwiggyError:
    # the same answer for a missing group and for a group you are not in
    return TwiggyError("GROUP_NOT_FOUND", "No such group order.", 404)


# --- lookup and authorisation ---------------------------------------------------
def _group(conn, group_id: str):
    row = conn.execute("SELECT * FROM group_sessions WHERE id = ?", (group_id,)).fetchone()
    if not row:
        raise _not_found()
    return row


def _expire(conn, group_id: str) -> None:
    conn.execute("UPDATE group_sessions SET status = 'EXPIRED', invite_hash = NULL WHERE id = ? AND status IN ('OPEN','CLOSED') AND expires_at < ?",
                 (group_id, time.time()))


def _member(conn, group_id: str, user: dict | None, token: str | None):
    """The caller's membership: the host by account, a guest by participant token."""
    row = None
    if token:
        row = conn.execute("SELECT * FROM group_members WHERE group_id = ? AND token_hash = ? AND active = 1", (group_id, _hash(token))).fetchone()
    elif user:
        row = conn.execute("SELECT * FROM group_members WHERE group_id = ? AND user_id = ? AND active = 1", (group_id, user["id"])).fetchone()
    if not row:
        raise _not_found()
    return row


def _host(conn, group_id: str, user: dict):
    group = _group(conn, group_id)
    if group["host_id"] != user["id"]:
        member = conn.execute("SELECT 1 FROM group_members WHERE group_id = ? AND user_id = ?", (group_id, user["id"])).fetchone()
        raise TwiggyError("NOT_HOST", "Only the host can do that.", 403) if member else _not_found()
    return group


def _require(group, *statuses: str) -> None:
    if group["status"] not in statuses:
        code = {"EXPIRED": "GROUP_EXPIRED", "CANCELLED": "GROUP_CANCELLED", "PLACED": "GROUP_PLACED"}.get(group["status"], "GROUP_CLOSED")
        message = {"GROUP_EXPIRED": "This group order has expired.", "GROUP_CANCELLED": "This group order was cancelled.",
                   "GROUP_PLACED": "This group order has already been placed.",
                   "GROUP_CLOSED": "This group order is closed to changes." if group["status"] == "CLOSED" else "This group order is still open."}[code]
        raise TwiggyError(code, message, 409)


def _restrictions(conn, member) -> rules.Restrictions:
    if member["user_id"]:  # the host: always the current account profile
        return users.restrictions_of(users.get_user(member["user_id"]))
    return rules.Restrictions(member["diet"], tuple(json.loads(member["allergens"])))


def _members(conn, group_id: str) -> dict:
    return {r["id"]: r for r in conn.execute("SELECT * FROM group_members WHERE group_id = ? AND active = 1 ORDER BY joined_at", (group_id,))}


def _lines(conn, group_id: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM group_lines WHERE group_id = ? ORDER BY id", (group_id,)).fetchall()
    return [{"id": r["id"], "member_id": r["member_id"], "dish": catalog.get_dish(conn, r["dish_id"]), "quantity": r["quantity"],
             "shared_with": json.loads(r["shared_with"])} for r in rows]


def _consumers(line: dict) -> list[str]:
    return [line["member_id"], *line["shared_with"]]


def _shares(lines: list[dict]) -> dict[str, int]:
    """Each person's food subtotal; a shared dish is split evenly, rounded up."""
    out: dict[str, int] = {}
    for line in lines:
        people = _consumers(line)
        for member_id in people:
            out[member_id] = out.get(member_id, 0) + math.ceil(line["dish"]["price"] * line["quantity"] / len(people))
    return out


def _quote(conn, group, lines: list[dict]) -> dict:
    host = users.get_user(group["host_id"])
    restaurant = catalog.get_restaurant_row(conn, group["restaurant_id"])
    quoted = pricing.quote([(x["dish"]["price"], x["quantity"], x["dish"]["prep_minutes"]) for x in lines], catalog.distance_for(host, restaurant))
    quoted.pop("prep_minutes")
    if not lines:
        quoted = {**{k: 0 for k in quoted}}
    return quoted


def _limit_for(group, member) -> int | None:
    limits = [x for x in (group["per_person_limit"], member["budget_limit"]) if x]
    return min(limits) if limits else None


def _problems(conn, members: dict, line: dict) -> dict[str, list[str]]:
    """member id -> why that consumer must not eat this dish."""
    out = {}
    for member_id in _consumers(line):
        member = members.get(member_id)
        if member and (reasons := rules.violations(line["dish"], _restrictions(conn, member))):
            out[member_id] = reasons
    return out


def _check_line(conn, group, members: dict, actor, line: dict, all_lines: list[dict]) -> None:
    """Everyone who will eat it, then the personal and group budgets, with this change applied."""
    problems = _problems(conn, members, line)
    if actor["id"] in problems:
        raise TwiggyError("UNSAFE_DISH", f"{line['dish']['name']} was not added: it {'; '.join(problems[actor['id']])}.", 409,
                          reasons=problems[actor["id"]])
    if problems:  # say who, never why: another person's allergies are theirs
        names = ", ".join(members[m]["name"] for m in problems)
        raise TwiggyError("UNSAFE_FOR_CONSUMER", f"{line['dish']['name']} does not fit the dietary needs of {names}, so it cannot be shared with them.", 409)
    shares = _shares(all_lines)
    for member_id in _consumers(line):
        member = members[member_id]
        limit = _limit_for(group, member)
        if limit and shares.get(member_id, 0) > limit:
            whose = "your" if member_id == actor["id"] else f"{member['name']}'s"
            raise TwiggyError("OVER_PERSON_LIMIT", f"That would take {whose} food total over the spending limit.", 409)
    if group["max_total"] and _quote(conn, group, all_lines)["total"] > group["max_total"]:
        raise TwiggyError("OVER_GROUP_BUDGET", f"That would take the whole order over the group limit of ₹{group['max_total']}.", 409,
                          limit=group["max_total"])


def _touch(conn, group_id: str) -> None:
    conn.execute("UPDATE group_sessions SET version = version + 1 WHERE id = ?", (group_id,))


def _require_open_restaurant(conn, group) -> None:
    restaurant = catalog.get_restaurant_row(conn, group["restaurant_id"])
    if not catalog.open_now(restaurant):
        raise TwiggyError("RESTAURANT_CLOSED", f"{restaurant['name']} is closed and is not taking orders.", 409)
    if restaurant["city"] != users.get_user(group["host_id"])["city"]:
        raise TwiggyError("OUT_OF_CITY", "The restaurant does not deliver to the host's city.", 409)


_ALPHABETS = ("LATIN", "DEVANAGARI", "BENGALI", "TAMIL", "TELUGU", "KANNADA", "MALAYALAM", "GUJARATI", "GURMUKHI", "ORIYA", "ARABIC", "CJK", "HIRAGANA", "KATAKANA", "HANGUL")
_FILLERS = "\u115f\u1160\u3164\uffa0"  # letters that draw nothing


def _clean_name(name) -> str:
    """Letters of one alphabet, digits, spaces and simple punctuation. No invisible or filler characters, and
    no parentheses or colon (the page writes "(host)")."""
    raw = str(name).translate({0x2018: "'", 0x2019: "'", 0x02BC: "'"})  # phones type curly apostrophes
    text = "".join(c for c in unicodedata.normalize("NFKC", raw) if unicodedata.category(c)[0] != "C" and c not in "()[]" + _FILLERS)
    text = " ".join(text.split())[:40]
    alphabets = set()
    for c in text:
        kind = unicodedata.category(c)[0]
        if kind == "L" or kind == "M":
            script = unicodedata.name(c, "?").split(" ")[0]
            if script not in _ALPHABETS and not (kind == "M" and script == "COMBINING"):
                raise TwiggyError("INVALID_NAME", "Use letters, digits and spaces for your name.", 422)
            if kind == "L":
                alphabets.add(script)
        elif not (kind == "N" or c in " .'-_&"):
            raise TwiggyError("INVALID_NAME", "Use letters, digits and spaces for your name.", 422)
    if len(alphabets) > 1:
        raise TwiggyError("INVALID_NAME", "Write your name in one alphabet.", 422)
    return text


def _name_key(name: str) -> str:
    key = "".join(c for c in name.casefold() if c.isalnum()) or name.casefold()
    return key.removesuffix("host") or key  # "Hema host" reads like "Hema (host)", so it counts as Hema


def _check_quantity(quantity) -> None:
    if not isinstance(quantity, int) or isinstance(quantity, bool) or not 1 <= quantity <= MAX_QUANTITY:
        raise TwiggyError("INVALID_QUANTITY", f"quantity must be a whole number from 1 to {MAX_QUANTITY}.", 422)


# --- views ------------------------------------------------------------------
def _order_status(order_id: str, host_id: str) -> dict:
    order = orders.get(users.get_user(host_id), order_id)
    return {k: order[k] for k in ("id", "status", "restaurant_name", "total", "eta_minutes", "minutes_remaining", "timeline", "cancellable")}


@_purging
def view(group_id: str, *, user: dict | None = None, token: str | None = None) -> dict:
    with db.write() as conn:
        _expire(conn, group_id)
        me = _member(conn, group_id, user, token)
        group = _group(conn, group_id)
        members, lines = _members(conn, group_id), _lines(conn, group_id)
        restaurant = catalog.get_restaurant_row(conn, group["restaurant_id"])
        shares = _shares(lines)
        rows = []
        for line in lines:
            problems = _problems(conn, members, line)
            mine = line["member_id"] == me["id"]
            rows.append({
                "id": line["id"], "dish_id": line["dish"]["id"], "name": line["dish"]["name"], "quantity": line["quantity"],
                "unit_price": line["dish"]["price"], "line_total": line["dish"]["price"] * line["quantity"],
                "added_by": members[line["member_id"]]["name"], "member_id": line["member_id"], "mine": mine,
                "shared_with": [members[m]["name"] for m in line["shared_with"] if m in members],
                "can_remove": group["status"] == "OPEN" and (mine or bool(me["is_host"])),
                "can_edit": group["status"] == "OPEN" and mine, "eating": me["id"] in line["shared_with"],
                "can_share": group["status"] == "OPEN" and not mine,
                # your own reasons in full; for others only who it does not suit
                "problem": (f"You cannot eat this: {'; '.join(problems[me['id']])}." if me["id"] in problems else
                            f"Does not fit the dietary needs of {', '.join(members[m]['name'] for m in problems)}." if problems else None),
            })
        out = {
            "id": group["id"], "status": group["status"], "version": group["version"], "restaurant_id": group["restaurant_id"],
            "restaurant_name": restaurant["name"], "restaurant_open": catalog.open_now(restaurant),
            "max_total": group["max_total"], "per_person_limit": group["per_person_limit"], "expires_at": group["expires_at"],
            "is_host": bool(me["is_host"]),
            "me": {"id": me["id"], "name": me["name"], "diet": _restrictions(conn, me).diet,
                   "allergens": list(_restrictions(conn, me).allergens), "budget_limit": me["budget_limit"]},
            "members": [{"id": m["id"], "name": m["name"], "is_host": bool(m["is_host"]), "subtotal": shares.get(m["id"], 0)} for m in members.values()],
            "items": rows, "quote": _quote(conn, group, lines), "order": None,
        }
        order_id, host_id = group["order_id"], group["host_id"]
    if order_id:
        out["order"] = _order_status(order_id, host_id)
    return out


@_purging
def menu(group_id: str, *, user: dict | None = None, token: str | None = None) -> list[dict]:
    """The group's restaurant menu, judged against the caller's own restrictions."""
    with db.read() as conn:
        me = _member(conn, group_id, user, token)
        group = _group(conn, group_id)
        restrictions = _restrictions(conn, me)
        dishes = catalog.load_dishes(conn, "r.id = ?", (group["restaurant_id"],))
    out = []
    for dish in dishes:
        reasons = rules.violations(dish, restrictions)
        out.append({"dish_id": dish["id"], "name": dish["name"], "price": dish["price"], "veg_type": dish["veg_type"],
                    "spice_level": dish["spice_level"], "allergens": dish["allergens"], "safe_for_you": not reasons, "unsafe_reasons": reasons})
    return out


@_purging
def mine(user: dict) -> list[dict]:
    with db.write() as conn:
        rows = conn.execute("SELECT g.id, g.status, g.created_at, g.order_id, r.name restaurant_name FROM group_sessions g "
                            "JOIN restaurants r ON r.id = g.restaurant_id WHERE g.host_id = ? ORDER BY g.created_at DESC LIMIT 20", (user["id"],)).fetchall()
        for row in rows:
            _expire(conn, row["id"])
        return [{**dict(row), "status": _group(conn, row["id"])["status"]} for row in rows]


# --- lifecycle ----------------------------------------------------------------
def create(user: dict, restaurant_id: str, *, max_total: int | None = None, per_person_limit: int | None = None) -> dict:
    for value in (max_total, per_person_limit):
        if value is not None and not 1 <= value <= 1_000_000:
            raise TwiggyError("INVALID_BUDGET", "Limits must be between 1 and 1000000 rupees.", 422)
    group_id, invite, now = "grp_" + secrets.token_urlsafe(12), secrets.token_urlsafe(32), time.time()
    with db.write() as conn:
        restaurant = catalog.get_restaurant_row(conn, restaurant_id)
        if not catalog.open_now(restaurant) or restaurant["city"] != user["city"]:
            raise TwiggyError("RESTAURANT_UNAVAILABLE", "That restaurant cannot take your order right now.", 409)
        conn.execute("INSERT INTO group_sessions VALUES (?,?,?,'OPEN',?,?,?,0,NULL,?,?)",
                     (group_id, user["id"], restaurant_id, _hash(invite), max_total, per_person_limit, now, now + ttl_seconds()))
        conn.execute("INSERT INTO group_members VALUES (?,?,?,?,1,?,?,NULL,NULL,1,?)",
                     ("mem_" + uuid.uuid4().hex, group_id, user["id"], user["name"][:40], user["diet"], json.dumps(user["allergens"]), now))
    return {"group": view(group_id, user=user), "invite": invite}


def new_invite(user: dict, group_id: str) -> str:
    """Replace the invitation link; the old one stops working at once."""
    invite = secrets.token_urlsafe(32)
    with db.write() as conn:
        _expire(conn, group_id)
        group = _host(conn, group_id, user)
        _require(group, "OPEN")
        conn.execute("UPDATE group_sessions SET invite_hash = ? WHERE id = ?", (_hash(invite), group_id))
    return invite


def join(invite: str, name: str, *, diet: str = "nonveg", allergens=(), budget_limit: int | None = None) -> dict:
    name = _clean_name(name)
    if not name:
        raise TwiggyError("INVALID_NAME", "Enter a name so the others know who added what.", 422)
    diet, declared = users._check_diet(diet), users._allergen_list(allergens)
    if budget_limit is not None and not 1 <= budget_limit <= 1_000_000:
        raise TwiggyError("INVALID_BUDGET", "Your limit must be between 1 and 1000000 rupees.", 422)
    token = "gp_" + secrets.token_urlsafe(32)
    invalid = TwiggyError("INVALID_INVITE", "This invitation link is not valid any more. Ask the host for a new one.", 404)
    with db.write() as conn:
        row = conn.execute("SELECT id FROM group_sessions WHERE invite_hash = ?", (_hash(invite),)).fetchone()
        if not row:
            raise invalid
        _expire(conn, row["id"])
        group = _group(conn, row["id"])
        if group["status"] != "OPEN" or group["invite_hash"] != _hash(invite):
            raise invalid
        members = _members(conn, group["id"])
        if len(members) >= MAX_MEMBERS:
            raise TwiggyError("GROUP_FULL", f"A group order holds at most {MAX_MEMBERS} people.", 409)
        if _name_key(name) in {_name_key(m["name"]) for m in members.values()}:
            raise TwiggyError("NAME_TAKEN", "Someone in this group already uses that name.", 409)
        member_id = "mem_" + uuid.uuid4().hex
        conn.execute("INSERT INTO group_members VALUES (?,?,NULL,?,0,?,?,?,?,1,?)",
                     (member_id, group["id"], name, diet, declared, budget_limit, _hash(token), time.time()))
        _touch(conn, group["id"])
    return {"group_id": group["id"], "member_id": member_id, "participant_token": token}


@_purging
def update_me(group_id: str, changes: dict, *, user: dict | None = None, token: str | None = None) -> None:
    """A guest's own diet, allergies and limit. Items already added are re-judged, not silently removed.
    Once the group is closed only tightening is allowed, so a late allergy can still be declared."""
    with db.write() as conn:
        _expire(conn, group_id)
        me = _member(conn, group_id, user, token)
        group = _group(conn, group_id)
        _require(group, "OPEN", "CLOSED")
        if me["is_host"] and ({"diet", "allergens"} & changes.keys()):
            raise TwiggyError("USE_PROFILE", "The host's diet and allergies come from their Twiggy account.", 409)
        sets = {}
        if changes.get("diet") is not None:
            sets["diet"] = users._check_diet(changes["diet"])
        if changes.get("allergens") is not None:
            sets["allergens"] = users._allergen_list(changes["allergens"])
        if "budget_limit" in changes:
            value = changes["budget_limit"]
            if value is not None and not 1 <= value <= 1_000_000:
                raise TwiggyError("INVALID_BUDGET", "Your limit must be between 1 and 1000000 rupees.", 422)
            sets["budget_limit"] = value
        if group["status"] == "CLOSED" and (
                ("diet" in sets and rules.stricter_diet(me["diet"], sets["diet"]) != sets["diet"])
                or ("allergens" in sets and not set(json.loads(me["allergens"])) <= set(json.loads(sets["allergens"])))
                or ("budget_limit" in sets and me["budget_limit"] and (not sets["budget_limit"] or sets["budget_limit"] > me["budget_limit"]))):
            raise TwiggyError("GROUP_CLOSED", "The group is closed: you can add restrictions, not remove them.", 409)
        sets = {k: v for k, v in sets.items() if v != me[k]}  # saying the same thing again changes nothing
        if sets:
            conn.execute(f"UPDATE group_members SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), me["id"]))
            _touch(conn, group_id)


@_purging
def add_item(group_id: str, dish_id: str, quantity: int = 1, *, user: dict | None = None, token: str | None = None) -> None:
    _check_quantity(quantity)
    with db.write() as conn:
        _expire(conn, group_id)
        me = _member(conn, group_id, user, token)
        group = _group(conn, group_id)
        _require(group, "OPEN")
        _require_open_restaurant(conn, group)
        dish = catalog.get_dish(conn, dish_id)
        if dish["restaurant_id"] != group["restaurant_id"]:
            raise TwiggyError("WRONG_RESTAURANT", "That dish is not from this group's restaurant.", 409)
        members, lines = _members(conn, group_id), _lines(conn, group_id)
        existing = next((x for x in lines if x["member_id"] == me["id"] and x["dish"]["id"] == dish_id), None)
        if existing:  # adding again adds up, inside this transaction, so parallel clicks are not lost
            line = {**existing, "quantity": existing["quantity"] + quantity}
            _check_quantity(line["quantity"])
        else:
            line = {"id": None, "member_id": me["id"], "dish": dish, "quantity": quantity, "shared_with": []}
        _check_line(conn, group, members, me, line, [x for x in lines if x is not existing] + [line])
        conn.execute("INSERT INTO group_lines (group_id, member_id, dish_id, quantity, shared_with, created_at) VALUES (?,?,?,?,?,?) "
                     "ON CONFLICT (group_id, member_id, dish_id) DO UPDATE SET quantity = excluded.quantity",
                     (group_id, me["id"], dish_id, line["quantity"], json.dumps(line["shared_with"]), time.time()))
        _touch(conn, group_id)


@_purging
def set_sharing(group_id: str, line_id: int, eating: bool, *, user: dict | None = None, token: str | None = None) -> None:
    """Join or leave someone else's dish. Only for yourself: nobody can put a cost or a dish on another person."""
    with db.write() as conn:
        _expire(conn, group_id)
        me = _member(conn, group_id, user, token)
        group = _group(conn, group_id)
        _require(group, "OPEN")
        lines = _lines(conn, group_id)
        line = next((x for x in lines if x["id"] == line_id), None)
        if not line or line["member_id"] == me["id"]:
            raise TwiggyError("NOT_IN_GROUP", "There is no dish of someone else's with that id.", 404)
        shared = [m for m in line["shared_with"] if m != me["id"]] + ([me["id"]] if eating else [])
        changed = {**line, "shared_with": shared}
        if eating:
            members = _members(conn, group_id)
            _check_line(conn, group, members, me, changed, [changed if x is line else x for x in lines])
        conn.execute("UPDATE group_lines SET shared_with = ? WHERE id = ?", (json.dumps(shared), line_id))
        _touch(conn, group_id)


@_purging
def set_quantity(group_id: str, line_id: int, quantity: int, *, user: dict | None = None, token: str | None = None) -> None:
    _check_quantity(quantity)
    with db.write() as conn:
        _expire(conn, group_id)
        me = _member(conn, group_id, user, token)
        group = _group(conn, group_id)
        _require(group, "OPEN")
        lines = _lines(conn, group_id)
        line = next((x for x in lines if x["id"] == line_id), None)
        if not line:
            raise TwiggyError("NOT_IN_GROUP", "That item is no longer in the order.", 404)
        if line["member_id"] != me["id"]:
            raise TwiggyError("NOT_YOURS", "Only the person who added an item can change it.", 403)
        if quantity > line["quantity"]:
            _require_open_restaurant(conn, group)
            changed = {**line, "quantity": quantity}
            _check_line(conn, group, _members(conn, group_id), me, changed, [changed if x is line else x for x in lines])
        conn.execute("UPDATE group_lines SET quantity = ? WHERE id = ?", (quantity, line_id))
        _touch(conn, group_id)


@_purging
def remove_item(group_id: str, line_id: int, *, user: dict | None = None, token: str | None = None) -> None:
    with db.write() as conn:
        _expire(conn, group_id)
        me = _member(conn, group_id, user, token)
        _require(_group(conn, group_id), "OPEN")
        row = conn.execute("SELECT member_id FROM group_lines WHERE id = ? AND group_id = ?", (line_id, group_id)).fetchone()
        if not row:
            raise TwiggyError("NOT_IN_GROUP", "That item is no longer in the order.", 404)
        if row["member_id"] != me["id"] and not me["is_host"]:
            raise TwiggyError("NOT_YOURS", "Only the person who added an item, or the host, can remove it.", 403)
        conn.execute("DELETE FROM group_lines WHERE id = ?", (line_id,))
        _touch(conn, group_id)


def _drop_member(conn, group_id: str, member_id: str) -> None:
    conn.execute("DELETE FROM group_lines WHERE group_id = ? AND member_id = ?", (group_id, member_id))
    for row in conn.execute("SELECT id, shared_with FROM group_lines WHERE group_id = ?", (group_id,)).fetchall():
        shared = json.loads(row["shared_with"])
        if member_id in shared:
            conn.execute("UPDATE group_lines SET shared_with = ? WHERE id = ?", (json.dumps([m for m in shared if m != member_id]), row["id"]))
    conn.execute("UPDATE group_members SET active = 0, token_hash = NULL WHERE id = ?", (member_id,))
    _touch(conn, group_id)


@_purging
def leave(group_id: str, *, user: dict | None = None, token: str | None = None) -> None:
    with db.write() as conn:
        _expire(conn, group_id)
        me = _member(conn, group_id, user, token)
        _require(_group(conn, group_id), "OPEN", "CLOSED")
        if me["is_host"]:
            raise TwiggyError("HOST_CANNOT_LEAVE", "The host cannot leave. Cancel the group order instead.", 409)
        _drop_member(conn, group_id, me["id"])


def remove_member(user: dict, group_id: str, member_id: str) -> None:
    with db.write() as conn:
        _expire(conn, group_id)
        _require(_host(conn, group_id, user), "OPEN")
        member = _members(conn, group_id).get(member_id)
        if not member or member["is_host"]:
            raise TwiggyError("UNKNOWN_MEMBER", "No such participant.", 404)
        _drop_member(conn, group_id, member_id)
        conn.execute("UPDATE group_sessions SET invite_hash = NULL WHERE id = ?", (group_id,))


def close(user: dict, group_id: str) -> None:
    """Stop further changes. The invitation link stops working."""
    with db.write() as conn:
        _expire(conn, group_id)
        _require(_host(conn, group_id, user), "OPEN")
        conn.execute("UPDATE group_sessions SET status = 'CLOSED', invite_hash = NULL, version = version + 1 WHERE id = ?", (group_id,))


def reopen(user: dict, group_id: str) -> str:
    with db.write() as conn:
        _expire(conn, group_id)
        _require(_host(conn, group_id, user), "CLOSED")
        conn.execute("UPDATE group_sessions SET status = 'OPEN', version = version + 1 WHERE id = ?", (group_id,))
    return new_invite(user, group_id)


def cancel(user: dict, group_id: str) -> None:
    """Before placement the group is dropped; afterwards the order is cancelled under the usual rules."""
    with db.write() as conn:
        _expire(conn, group_id)
        group = _host(conn, group_id, user)
        if group["status"] != "PLACED":
            _require(group, *LIVE)
            conn.execute("UPDATE group_sessions SET status = 'CANCELLED', invite_hash = NULL, version = version + 1 WHERE id = ?", (group_id,))
            return
        order_id = group["order_id"]
    orders.cancel(user, order_id, "group order cancelled by the host")


# --- preview and confirmation ----------------------------------------------------
def _checked(conn, group, user: dict) -> tuple[dict, list[dict], dict]:
    """The combined order as it may be placed right now, or a refusal."""
    members, lines = _members(conn, group["id"]), _lines(conn, group["id"])
    if not lines:
        raise TwiggyError("EMPTY_GROUP", "Nobody has added anything yet.", 409)
    _require_open_restaurant(conn, group)
    for line in lines:
        if problems := _problems(conn, members, line):
            names = ", ".join(members[m]["name"] for m in problems)
            raise TwiggyError("UNSAFE_DISH", f"{line['dish']['name']} does not fit the dietary needs of {names}. Remove it first.", 409)
    shares = _shares(lines)
    over = [m["name"] for m in members.values() if _limit_for(group, m) and shares.get(m["id"], 0) > _limit_for(group, m)]
    if over:
        raise TwiggyError("OVER_PERSON_LIMIT", f"Over the spending limit: {', '.join(over)}.", 409)
    quoted = _quote(conn, group, lines)
    if group["max_total"] and quoted["total"] > group["max_total"]:
        raise TwiggyError("OVER_GROUP_BUDGET", f"Total ₹{quoted['total']} is over the group limit of ₹{group['max_total']}.", 409)
    by_dish: dict[str, dict] = {}
    for line in lines:
        dish = line["dish"]
        item = by_dish.setdefault(dish["id"], {"dish_id": dish["id"], "name": dish["name"], "quantity": 0, "unit_price": dish["price"],
                                               "line_total": 0, "veg_type": dish["veg_type"], "allergens": dish["allergens"]})
        item["quantity"] += line["quantity"]
        item["line_total"] += dish["price"] * line["quantity"]
    view_ = {**quoted, "version": group["version"], "items": list(by_dish.values()),
             "restaurant": catalog.restaurant_view(user, catalog.get_restaurant_row(conn, group["restaurant_id"]))}
    return view_, lines, members


def _snapshot(user: dict, view_: dict, lines: list[dict]) -> str:
    material = {"lines": [(x["member_id"], x["dish"]["id"], x["quantity"], x["dish"]["price"], x["shared_with"]) for x in lines],
                "total": view_["total"], "restaurant": view_["restaurant"]["id"],
                "host": [user["address"], user["lat"], user["lng"], user["city"], user["diet"], sorted(user["allergens"]), user["default_budget"]]}
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


def _confirmation(conn, user: dict, group, view_: dict, lines: list[dict], kind: str, parent: str | None = None) -> str:
    confirmation_id = ("gcn_" if kind == "preview" else "grc_") + secrets.token_urlsafe(24)
    conn.execute("INSERT INTO confirmations VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                 (confirmation_id, user["id"], kind, parent, group["version"], _snapshot(user, view_, lines), view_["total"],
                  json.dumps({"group_id": group["id"]}), time.time() + settings.confirmation_ttl_seconds))
    return confirmation_id


def preview(user: dict, group_id: str) -> dict:
    """Host only, and only once the group is closed, so nothing changes under the preview."""
    with db.write() as conn:
        _expire(conn, group_id)
        group = _host(conn, group_id, user)
        _require(group, "CLOSED")
        view_, lines, members = _checked(conn, group, user)
        confirmation_id = _confirmation(conn, user, group, view_, lines, "preview")
    shares = _shares(lines)
    reasons = orders._needs_reconfirmation(user, view_["total"])
    return {
        "confirmation_id": confirmation_id, "expires_in_seconds": settings.confirmation_ttl_seconds, "delivery_address": user["address"],
        "restaurant_name": view_["restaurant"]["name"], "items": view_["items"],
        **{k: view_[k] for k in ("subtotal", "delivery_fee", "platform_fee", "gst", "total", "eta_minutes")},
        "per_person": [{"name": members[m]["name"], "food_subtotal": s} for m, s in shares.items() if m in members],
        "needs_reconfirmation": bool(reasons), "reconfirmation_reasons": reasons,
    }


def confirm(user: dict, group_id: str, confirmation_id: str, reconfirmation_id: str | None = None) -> dict:
    """Place the previewed group order. Repeating a successful call returns the same order."""
    invalid = TwiggyError("INVALID_CONFIRMATION", "Unknown confirmation id. Preview the order again.", 409)
    pending: TwiggyError | None = None
    with db.write() as conn:
        _expire(conn, group_id)
        group = _host(conn, group_id, user)
        if group["status"] == "PLACED":
            row = conn.execute("SELECT confirmation_id FROM orders WHERE id = ?", (group["order_id"],)).fetchone()
            if row["confirmation_id"] != confirmation_id:
                raise TwiggyError("GROUP_PLACED", "This group order has already been placed.", 409, order_id=group["order_id"])
            return orders._order_view(conn, group["order_id"])
        _require(group, "CLOSED")
        first = conn.execute("SELECT * FROM confirmations WHERE id = ? AND user_id = ? AND kind = 'preview'", (confirmation_id, user["id"])).fetchone()
        if not first or json.loads(first["constraints"]).get("group_id") != group_id or first["used_at"] is not None:
            raise invalid
        if first["expires_at"] < time.time():
            raise TwiggyError("CONFIRMATION_EXPIRED", "The confirmation expired. Preview the order again.", 409)
        view_, lines, members = _checked(conn, group, user)
        if group["version"] != first["cart_version"] or _snapshot(user, view_, lines) != first["snapshot"]:
            raise TwiggyError("CART_CHANGED", "The order, a price or your profile changed since the preview. Preview it again.", 409)
        reasons = orders._needs_reconfirmation(user, view_["total"])
        second = None
        if reasons and reconfirmation_id:
            second = conn.execute("SELECT * FROM confirmations WHERE id = ? AND user_id = ? AND kind = 'reconfirm' AND parent_id = ? AND used_at IS NULL",
                                  (reconfirmation_id, user["id"], confirmation_id)).fetchone()
            if not second or second["expires_at"] < time.time():
                raise TwiggyError("INVALID_RECONFIRMATION", "The reconfirmation id is not valid for this order.", 409)
        elif reasons:
            again = _confirmation(conn, user, group, view_, lines, "reconfirm", parent=confirmation_id)
            pending = TwiggyError("RECONFIRMATION_REQUIRED", f"Not placed yet: {' and '.join(reasons)}. Confirm ₹{view_['total']} again.", 409,
                                  reconfirmation_id=again, total=view_["total"], reasons=reasons)
            pending.committed = True
        if not pending:
            order = orders._insert_order(conn, user, view_, confirmation_id)
            conn.execute("UPDATE confirmations SET used_at = ? WHERE id IN (?, ?)", (time.time(), confirmation_id, second["id"] if second else None))
            conn.execute("UPDATE group_sessions SET status = 'PLACED', order_id = ?, version = version + 1 WHERE id = ?", (order["id"], group_id))
            conn.executemany("INSERT INTO group_order_lines VALUES (?,?,?,?,?,?,?,?,?)", [
                (order["id"], group_id, x["member_id"], members[x["member_id"]]["name"],
                 json.dumps([members[m]["name"] for m in x["shared_with"] if m in members]), x["dish"]["id"], x["dish"]["name"],
                 x["quantity"], x["dish"]["price"]) for x in lines])
    if pending:
        raise pending  # outside the transaction so the second id is kept
    return order


def attribution(user: dict, order_id: str) -> list[dict]:
    orders.get(user, order_id)  # ownership
    with db.read() as conn:
        rows = conn.execute("SELECT member_name, shared_with, name, quantity, unit_price FROM group_order_lines WHERE order_id = ?", (order_id,)).fetchall()
    return [{**dict(r), "shared_with": json.loads(r["shared_with"])} for r in rows]
