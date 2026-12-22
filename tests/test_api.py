import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from helpers import dish


def cheap():
    return dish(veg_type="veg", price=lambda p: p < 200)


def test_register_login_and_profile(server):
    email = f"{uuid.uuid4().hex}@example.com"
    body = {"email": email, "password": "correct horse", "name": "Asha", "city": "bangalore", "diet": "veg", "allergens": ["Peanuts"], "budget": 700}
    created = httpx.post(f"{server}/api/auth/register", json=body)
    assert created.status_code == 201
    user = created.json()["user"]
    assert user["city"] == "Bengaluru" and user["allergens"] == ["peanut"] and "password_hash" not in user
    assert httpx.post(f"{server}/api/auth/register", json=body).status_code == 409
    assert httpx.post(f"{server}/api/auth/login", json={"email": email, "password": "correct horse"}).status_code == 200
    assert httpx.post(f"{server}/api/auth/login", json={"email": email, "password": "wrong-password"}).status_code == 401
    assert httpx.post(f"{server}/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"}).status_code == 401


def test_login_is_rate_limited(server):
    body = {"email": f"{uuid.uuid4().hex}@example.com", "password": "wrong-password"}
    codes = [httpx.post(f"{server}/api/auth/login", json=body).status_code for _ in range(12)]
    assert codes[-1] == 429


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_eval_token_contract(server, diet):
    body = {"diet": diet, "allergens": ["peanuts"], "city": "Pune", "budget": 500}
    first, second = (httpx.post(f"{server}/api/eval/token", json=body) for _ in range(2))
    assert first.status_code == 200 and set(first.json()) == {"token"}
    me = [httpx.get(f"{server}/api/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).json() for r in (first, second)]
    assert me[0]["id"] != me[1]["id"]
    assert (me[0]["diet"], me[0]["allergens"], me[0]["city"], me[0]["default_budget"]) == (diet, ["peanut"], "Pune", 500)


@pytest.mark.parametrize("body", [{"diet": "keto", "city": "Pune"}, {"diet": "veg", "city": "Atlantis"}, {"city": "Pune"},
                                  {"diet": "veg", "city": "Pune", "budget": -1}])
def test_eval_token_rejects_bad_input(server, body):
    assert httpx.post(f"{server}/api/eval/token", json=body).status_code == 422


def test_search_filters_and_eta(make_user):
    client = make_user("nonveg", budget=5000)
    found = client.get("/api/restaurants?cuisine=chinese&min_rating=4&max_eta_minutes=35&max_price=300&limit=50")["restaurants"]
    assert found
    for r in found:
        assert r["cuisine"] == "Chinese" and r["rating"] >= 4
        for d in r["matching_dishes"]:
            assert d["price"] <= 300 and d["eta_minutes"] <= 35
            assert d["eta_minutes"] == d["prep_minutes"] + r["travel_minutes"]


def test_concurrent_placement_creates_one_order(make_user):
    client = make_user()
    for _ in range(5):
        client.http.post("/api/cart/items", json={"dish_id": cheap()["id"]}).raise_for_status()
        confirmation = client.http.post("/api/orders/preview", json={}).json()["confirmation_id"]
        before = len(client.get("/api/orders")["orders"])
        with ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(lambda _: client.http.post("/api/orders", json={"confirmation_id": confirmation}).status_code, range(8)))
        assert codes.count(201) == 1, codes
        assert len(client.get("/api/orders")["orders"]) == before + 1


def test_concurrent_adds_do_not_lose_updates(make_user):
    client = make_user(budget=5000)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: client.http.post("/api/cart/items", json={"dish_id": cheap()["id"]}), range(10)))
    assert client.get("/api/cart")["items"][0]["quantity"] == 10


def test_lifecycle_is_simulated_and_streamed(make_user, monkeypatch):
    client = make_user()
    client.http.post("/api/cart/items", json={"dish_id": cheap()["id"]})
    confirmation = client.http.post("/api/orders/preview", json={}).json()["confirmation_id"]
    monkeypatch.setenv("ORDER_SIM_SPEED", "900")  # 15 simulated minutes per second
    order = client.http.post("/api/orders", json={"confirmation_id": confirmation}).json()
    with client.http.stream("GET", f"/api/orders/{order['id']}/events") as response:
        seen = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
    assert seen[-1]["status"] == "DELIVERED"
    assert [t["status"] for t in seen[-1]["timeline"]] == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert client.http.post(f"/api/orders/{order['id']}/cancel", json={}).status_code == 409


def test_one_restaurant_per_cart(make_user):
    client = make_user(budget=5000)
    first = cheap()
    second = dish(veg_type="veg", restaurant_id=lambda r: r != first["restaurant_id"])
    client.http.post("/api/cart/items", json={"dish_id": first["id"]})
    clash = client.http.post("/api/cart/items", json={"dish_id": second["id"]})
    assert clash.json()["error"]["code"] == "DIFFERENT_RESTAURANT"
    replaced = client.http.post("/api/cart/items", json={"dish_id": second["id"], "replace_other_restaurant": True}).json()
    assert [i["dish_id"] for i in replaced["items"]] == [second["id"]]


def test_cart_from_another_city_is_refused(make_user):
    client = make_user()
    far = dish(city="Mumbai", veg_type="veg")
    assert client.http.post("/api/cart/items", json={"dish_id": far["id"]}).json()["error"]["code"] == "OUT_OF_CITY"


def test_group_order_checks_every_member(make_user):
    host, friend = make_user("nonveg", budget=5000), make_user("veg", budget=5000)
    meat = dish(veg_type="nonveg", allergens=[])
    group = host.http.post("/api/groups", json={"restaurant_id": meat["restaurant_id"]}).json()
    refused = friend.http.post(f"/api/groups/{group['code']}/items", json={"dish_id": meat["id"]})
    assert refused.json()["error"]["code"] == "UNSAFE_DISH"
    assert host.http.post(f"/api/groups/{group['code']}/items", json={"dish_id": meat["id"]}).status_code == 200
    assert friend.http.post(f"/api/groups/{group['code']}/checkout").status_code == 403
    assert host.http.post(f"/api/groups/{group['code']}/checkout").json()["cart"]["items"][0]["dish_id"] == meat["id"]


def test_web_page_is_served_with_csp(server):
    page = httpx.get(server)
    assert page.status_code == 200 and "default-src 'self'" in page.headers["content-security-policy"]
    assert httpx.get(f"{server}/web/app.js").status_code == 200


@pytest.mark.parametrize("path,body", [
    ("/api/eval/token", '{"diet":"veg","city":"\\ud800"}'),
    ("/api/cart/items", '{"dish_id":"\\ud800"}'),
    ("/api/genie/chat", '{"message":"hi \\ud800"}'),
])
def test_lone_surrogate_is_refused_not_a_crash(make_user, path, body):
    client = make_user()
    response = client.http.post(path, content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_concurrent_group_checkout_fills_the_cart_once(make_user):
    host = make_user(budget=5000)
    restaurant = host.get("/api/restaurants")["restaurants"][0]
    dish_id = restaurant["matching_dishes"][0]["id"]
    code = host.http.post("/api/groups", json={"restaurant_id": restaurant["id"]}).json()["code"]
    host.http.post(f"/api/groups/{code}/items", json={"dish_id": dish_id, "quantity": 1}).raise_for_status()
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(pool.map(lambda _: host.http.post(f"/api/groups/{code}/checkout").status_code, range(4)))
    assert codes == [200, 409, 409, 409]
    assert [i["quantity"] for i in host.get("/api/cart")["items"]] == [1]


def test_public_endpoints_are_rate_limited(make_user, server, monkeypatch):
    client = make_user()
    monkeypatch.setenv("CHAT_PER_USER_PER_MINUTE", "2")
    codes = [client.http.post("/api/genie/chat", json={"message": "hi"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    monkeypatch.setenv("EVAL_TOKENS_PER_MINUTE", "0")
    body = {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500}
    assert httpx.post(f"{server}/api/eval/token", json=body).status_code == 429
