"""Shared-link group orders over the real HTTP API."""
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

from conftest import free_port
from helpers import DISHES, RESTAURANTS, call, dish

ROOT = Path(__file__).resolve().parent.parent


def menu_of(restaurant_id):
    return [d for d in DISHES if d["restaurant_id"] == restaurant_id]


def pick_restaurant():
    """An open restaurant with a veg dairy-free dish, a veg dairy dish and a nonveg dish."""
    for r in RESTAURANTS.values():
        dishes = menu_of(r["id"])
        veg = [d for d in dishes if d["veg_type"] == "veg"]
        if (r["city"] == "Bengaluru" and r["is_open"] and r["open_hours"] == "10:00-23:00" and any("dairy" in d["allergens"] for d in veg)
                and any(not d["allergens"] for d in veg) and any(d["veg_type"] == "nonveg" for d in dishes)):
            return r["id"], next(d for d in veg if not d["allergens"]), next(d for d in veg if "dairy" in d["allergens"]), \
                next(d for d in dishes if d["veg_type"] == "nonveg")
    raise LookupError


RESTAURANT, PLAIN, DAIRY, MEAT = pick_restaurant()


class Guest:
    def __init__(self, server, invite, name, **profile):
        response = httpx.post(f"{server}/api/group-orders/join", json={"invite": invite, "name": name, **profile})
        response.raise_for_status()
        body = response.json()
        self.id, self.member = body["group_id"], body["member_id"]
        self.url = f"{server}/api/group-orders/{self.id}"
        self.http = httpx.Client(base_url=f"{server}/api/group-orders/{self.id}", headers={"X-Participant-Token": body["participant_token"]}, timeout=30)

    def view(self):
        return self.http.get(self.url).json()

    def add(self, dish, quantity=1):
        return self.http.post("/items", json={"dish_id": dish["id"], "quantity": quantity})

    def share(self, dish):
        line = next(i for i in self.view()["items"] if i["dish_id"] == dish["id"] and not i["mine"])
        return self.http.put(f"/items/{line['id']}/me")


def start(make_user, server, budget=5000, **limits):
    host = make_user("nonveg", budget=budget)
    response = host.http.post("/api/group-orders", json={"restaurant_id": RESTAURANT, **limits})
    assert response.status_code == 201, response.text
    body = response.json()
    return host, body["group"]["id"], body["invite"]


def code(response):
    return response.json()["error"]["code"]


def test_join_add_close_preview_confirm(make_user, server):
    host, gid, invite = start(make_user, server)
    asha, ravi = Guest(server, invite, "Asha"), Guest(server, invite, "Ravi")
    assert asha.add(PLAIN).status_code == 201 and ravi.add(MEAT, 2).status_code == 201
    assert host.http.post(f"/api/group-orders/{gid}/items", json={"dish_id": DAIRY["id"]}).status_code == 201
    view = asha.view()
    assert {(i["added_by"], i["name"]) for i in view["items"]} >= {("Asha", PLAIN["name"]), ("Ravi", MEAT["name"])}
    subtotal = PLAIN["price"] + 2 * MEAT["price"] + DAIRY["price"]
    assert view["quote"]["subtotal"] == subtotal and view["quote"]["total"] > subtotal
    assert code(host.http.post(f"/api/group-orders/{gid}/preview")) == "GROUP_CLOSED"  # must be closed first
    assert host.http.post(f"/api/group-orders/{gid}/close").status_code == 200
    assert code(asha.add(PLAIN)) == "GROUP_CLOSED"
    preview = host.http.post(f"/api/group-orders/{gid}/preview").json()
    assert preview["total"] == view["quote"]["total"]
    order = host.http.post(f"/api/group-orders/{gid}/confirm", json={"confirmation_id": preview["confirmation_id"]})
    if order.status_code == 409 and code(order) == "RECONFIRMATION_REQUIRED":
        again = order.json()["error"]["details"]["reconfirmation_id"]
        order = host.http.post(f"/api/group-orders/{gid}/confirm", json={"confirmation_id": preview["confirmation_id"], "reconfirmation_id": again})
    order = order.json()
    assert order["total"] == preview["total"]
    repeat = host.http.post(f"/api/group-orders/{gid}/confirm", json={"confirmation_id": preview["confirmation_id"]})
    assert repeat.json()["id"] == order["id"] and len(host.get("/api/orders")["orders"]) == 1
    assert ravi.view()["order"]["id"] == order["id"] and "address" not in ravi.view()["order"]
    lines = host.get(f"/api/group-orders/{gid}/attribution/{order['id']}")["lines"]
    assert {line["member_name"] for line in lines} == {"Asha", "Ravi", "Evaluation user"}


def test_a_participant_cannot_touch_anothers_items_or_act_as_host(make_user, server):
    host, gid, invite = start(make_user, server)
    asha, ravi = Guest(server, invite, "Asha"), Guest(server, invite, "Ravi")
    asha.add(PLAIN)
    line = asha.view()["items"][0]["id"]
    assert code(ravi.http.put(f"/items/{line}", json={"quantity": 5})) == "NOT_YOURS"
    assert code(ravi.http.delete(f"/items/{line}")) == "NOT_YOURS"
    for action in ("close", "preview", "cancel", "invite", "reopen"):
        assert ravi.http.post(f"/{action}").status_code == 403, action
    assert httpx.post(f"{server}/api/group-orders/{gid}/close").status_code == 401
    assert httpx.get(f"{server}/api/group-orders/{gid}", headers={"X-Participant-Token": "gp_forged"}).status_code == 404
    outsider = make_user()
    assert outsider.http.get(f"/api/group-orders/{gid}").status_code == 404
    assert outsider.http.post(f"/api/group-orders/{gid}/close").status_code == 404
    other_host, other_gid, other_invite = start(make_user, server)
    stranger = Guest(server, other_invite, "Asha")
    assert stranger.http.get(f"{server}/api/group-orders/{gid}").status_code == 404  # a token is for one group
    # the host may remove a line, but never rewrite it
    assert code(host.http.put(f"/api/group-orders/{gid}/items/{line}", json={"quantity": 3})) == "NOT_YOURS"
    assert host.http.delete(f"/api/group-orders/{gid}/items/{line}").status_code == 200


def test_invitations_expire_and_can_be_replaced(make_user, server, monkeypatch):
    host, gid, invite = start(make_user, server)
    fresh = host.http.post(f"/api/group-orders/{gid}/invite").json()["invite"]
    assert code(httpx.post(f"{server}/api/group-orders/join", json={"invite": invite, "name": "Late"})) == "INVALID_INVITE"
    Guest(server, fresh, "Asha")
    host.http.post(f"/api/group-orders/{gid}/close")
    assert code(httpx.post(f"{server}/api/group-orders/join", json={"invite": fresh, "name": "Later"})) == "INVALID_INVITE"
    monkeypatch.setenv("GROUP_TTL_SECONDS", "1")
    host2, gid2, invite2 = start(make_user, server)
    time.sleep(1.2)
    assert code(httpx.post(f"{server}/api/group-orders/join", json={"invite": invite2, "name": "Asha"})) == "INVALID_INVITE"
    assert host2.get(f"/api/group-orders/{gid2}")["status"] == "EXPIRED"
    assert code(host2.http.post(f"/api/group-orders/{gid2}/items", json={"dish_id": PLAIN["id"]})) == "GROUP_EXPIRED"


def test_restrictions_follow_the_person_who_eats(make_user, server):
    host, gid, invite = start(make_user, server)
    asha = Guest(server, invite, "Asha", diet="veg", allergens=["dairy"])
    ravi = Guest(server, invite, "Ravi", diet="nonveg")
    assert code(asha.add(DAIRY)) == "UNSAFE_DISH" and code(asha.add(MEAT)) == "UNSAFE_DISH"
    assert ravi.add(DAIRY).status_code == 201  # not for Asha, so fine
    assert code(asha.share(DAIRY)) == "UNSAFE_DISH"  # opting in is checked too
    assert code(ravi.http.put("/items/999999/me")) == "NOT_IN_GROUP"
    listing = {d["dish_id"]: d for d in asha.http.get("/menu").json()["dishes"]}
    assert not listing[DAIRY["id"]]["safe_for_you"] and listing[PLAIN["id"]]["safe_for_you"]
    others = ravi.view()
    assert others["me"]["allergens"] == [] and all("allergens" not in m for m in others["members"])


def test_a_later_allergy_blocks_checkout(make_user, server):
    host, gid, invite = start(make_user, server)
    asha = Guest(server, invite, "Asha")
    asha.add(DAIRY)
    asha.http.patch("/me", json={"allergens": ["dairy"]})
    assert "cannot eat" in asha.view()["items"][0]["problem"]
    host.http.post(f"/api/group-orders/{gid}/close")
    assert code(host.http.post(f"/api/group-orders/{gid}/preview")) == "UNSAFE_DISH"


def test_personal_and_group_budgets(make_user, server):
    host, gid, invite = start(make_user, server, per_person_limit=PLAIN["price"] * 2, max_total=PLAIN["price"] * 6)
    asha = Guest(server, invite, "Asha")
    ravi = Guest(server, invite, "Ravi", budget_limit=PLAIN["price"])
    assert asha.add(PLAIN, 2).status_code == 201
    assert code(asha.add(PLAIN)) == "OVER_PERSON_LIMIT"
    assert code(ravi.add(PLAIN, 2)) == "OVER_PERSON_LIMIT"  # their own, tighter limit
    assert ravi.add(PLAIN).status_code == 201
    assert code(host.http.post(f"/api/group-orders/{gid}/items", json={"dish_id": MEAT["id"], "quantity": 20})) in ("OVER_PERSON_LIMIT", "OVER_GROUP_BUDGET")


def test_above_2000_needs_a_second_confirmation_from_the_host(make_user, server):
    host, gid, invite = start(make_user, server, budget=100000)
    asha = Guest(server, invite, "Asha")
    assert asha.add(MEAT, min(20, 2100 // MEAT["price"] + 1)).status_code == 201
    host.http.post(f"/api/group-orders/{gid}/close")
    preview = host.http.post(f"/api/group-orders/{gid}/preview").json()
    assert preview["total"] > 2000 and preview["needs_reconfirmation"]
    first = host.http.post(f"/api/group-orders/{gid}/confirm", json={"confirmation_id": preview["confirmation_id"]})
    assert code(first) == "RECONFIRMATION_REQUIRED" and host.get("/api/orders")["orders"] == []
    again = first.json()["error"]["details"]["reconfirmation_id"]
    assert host.http.post(f"/api/group-orders/{gid}/confirm", json={"confirmation_id": preview["confirmation_id"], "reconfirmation_id": again}).status_code == 200


def test_group_confirmation_ids_are_not_interchangeable(make_user, server):
    host, gid, invite = start(make_user, server)
    host.http.post(f"/api/group-orders/{gid}/items", json={"dish_id": PLAIN["id"]})
    host.http.post(f"/api/group-orders/{gid}/close")
    preview = host.http.post(f"/api/group-orders/{gid}/preview").json()
    assert call(host, "place_order", confirmation_id=preview["confirmation_id"])["error"]["code"] == "INVALID_CONFIRMATION"
    call(host, "add_to_cart", dish_id=PLAIN["id"])
    personal = call(host, "preview_order")["preview"]["confirmation_id"]
    assert code(host.http.post(f"/api/group-orders/{gid}/confirm", json={"confirmation_id": personal})) == "INVALID_CONFIRMATION"
    host.http.post(f"/api/group-orders/{gid}/reopen")
    host.http.post(f"/api/group-orders/{gid}/items", json={"dish_id": PLAIN["id"]})
    host.http.post(f"/api/group-orders/{gid}/close")
    assert code(host.http.post(f"/api/group-orders/{gid}/confirm", json={"confirmation_id": preview["confirmation_id"]})) == "CART_CHANGED"


def test_concurrent_adds_are_not_lost_and_concurrent_confirms_place_once(make_user, server):
    host, gid, invite = start(make_user, server, budget=100000)
    guests = [Guest(server, invite, f"Friend {i}") for i in range(4)]
    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(lambda i: guests[i % 4].add(PLAIN).status_code, range(12)))
    assert codes == [201] * 12 and sum(i["quantity"] for i in guests[0].view()["items"]) == 12
    host.http.post(f"/api/group-orders/{gid}/close")
    preview = host.http.post(f"/api/group-orders/{gid}/preview").json()
    body = {"confirmation_id": preview["confirmation_id"]}
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda _: host.http.post(f"/api/group-orders/{gid}/confirm", json=body), range(6)))
    if results[0].status_code == 409:  # large total: confirm twice
        body["reconfirmation_id"] = results[0].json()["error"]["details"]["reconfirmation_id"]
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda _: host.http.post(f"/api/group-orders/{gid}/confirm", json=body), range(6)))
    assert {r.json()["id"] for r in results if r.status_code == 200} and len(host.get("/api/orders")["orders"]) == 1


def test_leaving_removes_only_your_part(make_user, server):
    host, gid, invite = start(make_user, server)
    asha, ravi = Guest(server, invite, "Asha"), Guest(server, invite, "Ravi")
    asha.add(PLAIN)
    ravi.add(MEAT)
    assert asha.share(MEAT).status_code == 200
    assert ravi.view()["items"][-1]["shared_with"] == ["Asha"]
    assert asha.http.post("/leave").status_code == 200 and asha.http.get(asha.url).status_code == 404
    view = ravi.view()
    assert [(i["added_by"], i["shared_with"]) for i in view["items"]] == [("Ravi", [])]
    assert code(httpx.post(f"{server}/api/group-orders/join", json={"invite": invite, "name": "ravi"})) == "NAME_TAKEN"


def test_tokens_are_stored_only_as_hashes(make_user, server):
    host, gid, invite = start(make_user, server)
    guest = Guest(server, invite, "Asha")
    with sqlite3.connect(os.environ["DATABASE_PATH"]) as conn:
        dump = "\n".join(conn.iterdump())
    assert invite not in dump and guest.http.headers["X-Participant-Token"] not in dump


def run_server(database: Path):
    port = free_port()
    env = {**os.environ, "DATABASE_PATH": str(database), "PORT": str(port), "MCP_INTERNAL_URL": f"http://127.0.0.1:{port}/mcp"}
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=ROOT, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            httpx.get(f"{base}/health", timeout=1).raise_for_status()
            return process, base
        except httpx.HTTPError:
            time.sleep(0.2)
    process.kill()
    raise RuntimeError("server did not start")


def test_a_group_survives_a_server_restart(tmp_path):
    database = tmp_path / "restart.db"
    process, base = run_server(database)
    try:
        token = httpx.post(f"{base}/api/eval/token", json={"diet": "nonveg", "city": "Bengaluru", "budget": 3000}).json()["token"]
        auth = {"Authorization": f"Bearer {token}"}
        created = httpx.post(f"{base}/api/group-orders", headers=auth, json={"restaurant_id": RESTAURANT}).json()
        guest = Guest(base, created["invite"], "Asha", allergens=["dairy"])
        guest.add(PLAIN, 2)
    finally:
        process.terminate()
        process.wait(20)
    process, base = run_server(database)
    try:
        headers = {"X-Participant-Token": guest.http.headers["X-Participant-Token"]}
        view = httpx.get(f"{base}/api/group-orders/{created['group']['id']}", headers=headers).json()
        assert view["items"][0]["quantity"] == 2 and view["me"]["allergens"] == ["dairy"]
        assert httpx.get(f"{base}/api/group-orders/{created['group']['id']}", headers=auth).json()["is_host"]
    finally:
        process.terminate()
        process.wait(20)


def test_upgrading_an_existing_database_keeps_its_data(tmp_path, monkeypatch):
    """A database made by the previous schema, with a user, a cart, a placed order, and a conversation,
    is migrated by the real code while preserving data and 4-column legacy writer compatibility."""
    import json
    from app import db, seed
    from app.genie import agent
    from app.services import cart, orders

    old_schema = tmp_path / "old_schema"
    old_schema.mkdir()
    shutil.copy(db.MIGRATIONS / "001_init.sql", old_schema)
    database = tmp_path / "old.db"
    monkeypatch.setenv("DATABASE_PATH", str(database))
    monkeypatch.setenv("TWIGGY_NOW", "2026-01-15T13:00:00")
    with monkeypatch.context() as previous:
        previous.setattr(db, "MIGRATIONS", old_schema)
        seed.seed()
        with db.write() as conn:
            conn.execute("INSERT INTO users VALUES ('u_old','old@example.com',NULL,'Old','veg','[\"peanut\"]',5000,'Pune','Pune',18.5,73.8,'2026-01-01')")
            conn.execute("INSERT INTO conversations VALUES (?,?,?,?)", ("conv_old1", "u_old", json.dumps({"last_order_id": "ord_1"}), 123.0))
        with db.read() as conn:
            user = dict(conn.execute("SELECT * FROM users WHERE id = 'u_old'").fetchone())
        user["allergens"] = ["peanut"]
        item = dish(city="Pune", veg_type="veg", allergens=[])
        cart.add(user, item["id"], 1)
        orders.place(user, orders.preview(user)["confirmation_id"])
        cart.add(user, item["id"], 2)  # and something still in the cart

    orig_tables = ("users", "carts", "cart_items", "confirmations", "orders", "order_events", "restaurants", "dishes", "conversations")
    with db.read() as conn:
        cols = {t: [r[1] for r in conn.execute(f"PRAGMA table_info({t})")] for t in orig_tables}

    def snapshot() -> dict:
        with db.read() as conn:
            return {t: sorted(tuple(r) for r in conn.execute(f"SELECT {','.join(cols[t])} FROM {t}")) for t in orig_tables}

    before = snapshot()
    assert before["orders"] and before["cart_items"] and before["conversations"]
    expected = [
        "002_group_sessions.sql",
        "003_ai_connections.sql",
        "004_intent_shadow.sql",
        "005_conversation_version.sql",
        "006_turn_traces.sql",
        "007_fsm_effects.sql",
        "008_conversation_version_repair.py",
        "009_idempotency.sql",
        "010_fsm_effect_claims.sql",
    ]
    assert db.migrate() == expected and db.migrate() == []
    assert snapshot() == before

    new = ("group_sessions", "group_members", "group_lines", "group_order_lines")
    additive = ("intent_shadow_logs", "turn_traces", "conversation_versions", "fsm_effects")
    with db.read() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        keys = {t: {r["table"] for r in conn.execute(f"PRAGMA foreign_key_list({t})")} for t in new}
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        # conversations keeps its exact 4-column positional shape for rollback compatibility
        conv_cols = [r[1] for r in conn.execute("PRAGMA table_info(conversations)")]
        assert conv_cols == ["id", "user_id", "state", "updated_at"]
        # Migrated conversation defaults to version 0 in conversation_versions
        ver_row = conn.execute("SELECT version FROM conversation_versions WHERE conversation_id = 'conv_old1'").fetchone()
        assert ver_row is not None and ver_row[0] == 0
        # Each migration recorded exactly once
        mig_rows = [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")]
        assert mig_rows == ["001_init.sql", *expected]
        assert len(mig_rows) == len(set(mig_rows))
    assert set(new) <= tables and set(additive) <= tables
    assert {
        "idx_group_sessions_host",
        "idx_intent_shadow_conv",
        "idx_intent_shadow_created",
        "idx_turn_traces_conv",
        "idx_turn_traces_user",
        "idx_turn_traces_created",
        "idx_turn_traces_eval",
    } <= indexes
    assert {"users", "restaurants", "orders"} <= keys["group_sessions"] and "group_sessions" in keys["group_members"]

    # load_state / save_state after upgrade preserve data and bump version
    state = agent.load_state("u_old", "conv_old1")
    assert state["last_order_id"] == "ord_1"
    agent.save_state("u_old", "conv_old1", state)
    with db.read() as conn:
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id = 'conv_old1'").fetchone()[0] == 1

    # Unmodified legacy 4-column writer SQL (677611d / a1d62a3) continues to work and bumps version
    with db.write() as conn:
        conn.execute(
            "INSERT INTO conversations VALUES (?,?,?,?) "
            "ON CONFLICT (id) DO UPDATE SET state = excluded.state, updated_at = excluded.updated_at "
            "WHERE conversations.user_id = excluded.user_id",
            ("conv_legacy_new", "u_old", json.dumps({"legacy": True}), 200.0),
        )
        conn.execute(
            "INSERT INTO conversations VALUES (?,?,?,?) "
            "ON CONFLICT (id) DO UPDATE SET state = excluded.state, updated_at = excluded.updated_at "
            "WHERE conversations.user_id = excluded.user_id",
            ("conv_old1", "u_old", json.dumps({"legacy_update": True}), 201.0),
        )
    with db.read() as conn:
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id = 'conv_legacy_new'").fetchone()[0] == 1
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id = 'conv_old1'").fetchone()[0] == 2
        assert json.loads(conn.execute("SELECT state FROM conversations WHERE id = 'conv_old1'").fetchone()[0]) == {"legacy_update": True}


def test_nobody_can_assign_a_dish_or_cost_to_someone_else(make_user, server):
    host, gid, invite = start(make_user, server)
    mal, vic = Guest(server, invite, "Mal"), Guest(server, invite, "Vic", budget_limit=PLAIN["price"])
    refused = mal.http.post("/items", json={"dish_id": PLAIN["id"], "quantity": 5, "shared_with": [vic.member]})
    assert refused.status_code == 422  # there is no such field
    assert vic.add(PLAIN).status_code == 201


def test_removal_rotates_the_link_and_names_cannot_be_imitated(make_user, server):
    host, gid, invite = start(make_user, server)
    mal = Guest(server, invite, "Hema")
    for imitation in ("Hema\u200b", "H\u0435ma", "hema (host)", "H E M A"):
        response = httpx.post(f"{server}/api/group-orders/join", json={"invite": invite, "name": imitation})
        assert response.status_code in (409, 422), imitation
    assert host.http.delete(f"/api/group-orders/{gid}/members/{mal.member}").status_code == 200
    assert code(httpx.post(f"{server}/api/group-orders/join", json={"invite": invite, "name": "Hema"})) == "INVALID_INVITE"


def test_a_late_allergy_can_be_declared_but_not_withdrawn(make_user, server):
    host, gid, invite = start(make_user, server)
    asha = Guest(server, invite, "Asha", allergens=["soy"])
    asha.add(DAIRY)
    host.http.post(f"/api/group-orders/{gid}/close")
    assert code(asha.http.patch("/me", json={"allergens": []})) == "GROUP_CLOSED"
    assert asha.http.patch("/me", json={"allergens": ["soy", "dairy"]}).status_code == 200
    assert code(host.http.post(f"/api/group-orders/{gid}/preview")) == "UNSAFE_DISH"
    assert asha.http.post("/leave").status_code == 200


def test_joining_is_rate_limited(make_user, server, monkeypatch):
    monkeypatch.setenv("GROUP_JOINS_PER_MINUTE", "0")
    response = httpx.post(f"{server}/api/group-orders/join", json={"invite": "x" * 43, "name": "Asha"})
    assert response.status_code == 429


# ---- participant access lifetime -------------------------------------------------------------------------
def age(column_sql: str, *args) -> None:
    from app import db
    with db.write() as conn:
        conn.execute(column_sql, args)


def member_row(member_id: str) -> dict:
    from app import db
    with db.read() as conn:
        return dict(conn.execute("SELECT * FROM group_members WHERE id = ?", (member_id,)).fetchone())


DAY = 24 * 3600


def test_guest_access_ends_after_the_retention_period_of_an_expired_group(make_user, server):
    host, gid, invite = start(make_user, server)
    guest = Guest(server, invite, "Gita", diet="veg", allergens=["dairy"], budget_limit=900)
    age("UPDATE group_sessions SET expires_at = ? WHERE id = ?", time.time() - 60, gid)
    assert guest.http.get(guest.url).status_code == 200 and guest.http.get("/menu").status_code == 200  # within the period: look only
    assert guest.add(PLAIN).status_code == 409
    age("UPDATE group_sessions SET expires_at = ? WHERE id = ?", time.time() - DAY - 60, gid)
    for response in (guest.http.get(guest.url), guest.http.get("/menu"), guest.add(PLAIN),
                     guest.http.patch("/me", json={"allergens": []}), guest.http.post("/leave")):
        assert response.status_code == 404
    row = member_row(guest.member)
    assert row["token_hash"] is None and row["allergens"] == "[]" and row["diet"] == "nonveg" and row["budget_limit"] is None
    assert host.http.get(f"/api/group-orders/{gid}").status_code == 200  # the host keeps their own group


def test_a_placed_order_stays_visible_for_the_period_and_no_longer(make_user, server):
    host, gid, invite = start(make_user, server)
    guest = Guest(server, invite, "Gita", allergens=["dairy"])
    host.http.post(f"/api/group-orders/{gid}/items", json={"dish_id": PLAIN["id"]}).raise_for_status()
    host.http.post(f"/api/group-orders/{gid}/close").raise_for_status()
    shown = host.http.post(f"/api/group-orders/{gid}/preview").json()
    order = host.http.post(f"/api/group-orders/{gid}/confirm", json={"confirmation_id": shown["confirmation_id"]}).json()
    age("UPDATE group_sessions SET expires_at = ? WHERE id = ?", time.time() - 3 * DAY, gid)  # expiry no longer matters
    assert guest.http.get(guest.url).json()["order"]["id"] == order["id"]
    age("UPDATE orders SET placed_at = ? WHERE id = ?", time.time() - DAY - 60, order["id"])
    assert guest.http.get(guest.url).status_code == 404 and guest.http.get("/menu").status_code == 404
    assert member_row(guest.member)["allergens"] == "[]"
    assert host.http.get(f"/api/orders/{order['id']}").status_code == 200
    assert host.http.get(f"/api/group-orders/{gid}/attribution/{order['id']}").json()["lines"][0]["member_name"]


def test_guest_access_stays_revoked_after_a_restart(tmp_path, monkeypatch):
    database = tmp_path / "keep.db"
    process, base = run_server(database)
    try:
        token = httpx.post(f"{base}/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 5000}).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        created = httpx.post(f"{base}/api/group-orders", json={"restaurant_id": PLAIN["restaurant_id"]}, headers=headers).json()
        guest = Guest(base, created["invite"], "Gita", allergens=["dairy"])
    finally:
        process.terminate()
        process.wait(20)
    with sqlite3.connect(database) as conn:
        conn.execute("UPDATE group_sessions SET expires_at = ?", (time.time() - DAY - 60,))
    process, base = run_server(database)
    try:
        ticket = {"X-Participant-Token": guest.http.headers["X-Participant-Token"]}
        time.sleep(2)  # the background loop purges without anyone asking
        with sqlite3.connect(database) as conn:
            assert conn.execute("SELECT token_hash, allergens FROM group_members WHERE user_id IS NULL").fetchone() == (None, "[]")
        assert httpx.get(f"{base}/api/group-orders/{created['group']['id']}", headers=ticket).status_code == 404
    finally:
        process.terminate()
        process.wait(20)


def test_saying_the_same_thing_again_leaves_the_hosts_preview_valid(make_user, server):
    host, gid, invite = start(make_user, server)
    guest = Guest(server, invite, "Gita", allergens=["dairy"])
    host.http.post(f"/api/group-orders/{gid}/items", json={"dish_id": PLAIN["id"]}).raise_for_status()
    host.http.post(f"/api/group-orders/{gid}/close").raise_for_status()
    shown = host.http.post(f"/api/group-orders/{gid}/preview").json()
    assert guest.http.patch("/me", json={"allergens": ["dairy"]}).status_code == 200
    assert host.http.post(f"/api/group-orders/{gid}/confirm", json={"confirmation_id": shown["confirmation_id"]}).status_code == 200


def test_leaving_a_shared_dish_cannot_get_another_over_their_limit_ordered(make_user, server):
    host, gid, invite = start(make_user, server)
    asha = Guest(server, invite, "Asha", budget_limit=PLAIN["price"])
    bala, dev = Guest(server, invite, "Bala"), Guest(server, invite, "Dev")
    bala.add(PLAIN).raise_for_status()
    line = bala.view()["items"][0]["id"]
    for guest in (asha, dev):
        assert guest.http.put(f"/items/{line}/me").status_code == 200
    bala.http.put(f"/items/{line}", json={"quantity": 3}).raise_for_status()
    assert dev.http.delete(f"/items/{line}/me").status_code == 200  # leaving is always allowed
    host.http.post(f"/api/group-orders/{gid}/close").raise_for_status()
    refused = host.http.post(f"/api/group-orders/{gid}/preview")
    assert code(refused) == "OVER_PERSON_LIMIT" and "Asha" in refused.json()["error"]["message"]


def test_a_name_cannot_contain_a_comma(make_user, server):
    host, gid, invite = start(make_user, server)
    response = httpx.post(f"{server}/api/group-orders/join", json={"invite": invite, "name": "Asha, Bala"})
    assert response.status_code == 422
