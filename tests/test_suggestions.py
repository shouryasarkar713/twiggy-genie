"""Suggestions: time of day, a mocked weather provider, and the same safety rules as everything else."""
import json
import threading
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from helpers import DISHES, call

from app import clock, db
from app.services import catalog, suggestions, users, weather

BY_ID = {d["id"]: d for d in DISHES}


class Provider(BaseHTTPRequestHandler):
    """A test double for Open-Meteo."""
    reply: dict | str = {}
    hits: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        Provider.hits.append(self.path)
        if Provider.reply == "slow":
            threading.Event().wait(1.5)
        try:
            self.send_response(500 if Provider.reply == "error" else 200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            body = Provider.reply if isinstance(Provider.reply, dict) else {}
            self.wfile.write(json.dumps({"current": body}).encode())
        except OSError:
            pass  # the client gave up


def reading(temperature, rain=0.0, code=1):
    return {"temperature_2m": temperature, "precipitation": rain, "weather_code": code, "time": "2026-01-15T13:00"}


@pytest.fixture
def provider(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Provider.reply, Provider.hits = reading(24), []
    monkeypatch.setenv("WEATHER_ENABLED", "1")
    monkeypatch.setenv("WEATHER_URL", f"http://127.0.0.1:{server.server_port}/v1/forecast")
    monkeypatch.setenv("WEATHER_TIMEOUT_SECONDS", "0.5")
    weather._cache.clear()
    yield Provider
    server.shutdown()


@pytest.mark.parametrize("at,period", [("05:59", "late_night"), ("06:00", "breakfast"), ("10:59", "breakfast"), ("11:00", "lunch"),
                                       ("15:00", "afternoon_snack"), ("17:00", "evening_snack"), ("19:00", "dinner"), ("23:00", "late_night"),
                                       ("00:00", "late_night")])
def test_meal_periods(at, period):
    assert suggestions.meal_period(datetime.fromisoformat(f"2026-01-15T{at}:00")) == period


def test_the_period_is_the_citys_local_time_not_the_servers(make_user):
    user = users.user_from_token(make_user().token)
    with clock.at("2026-01-15T02:30:00+00:00"):  # 08:00 in India
        result = suggestions.suggest(user, users.restrictions_of(user))
    assert result["period"] == "breakfast" and result["local_time"] == "08:00" and result["timezone"] == "Asia/Kolkata"


def test_every_tag_matches_a_menu_dish_and_every_dish_is_tagged():
    names = {suggestions._base(d["name"]) for d in DISHES}
    assert set(suggestions.tags()) == names


@pytest.mark.parametrize("values,condition", [((24, 0, 1), "pleasant"), ((34, 0, 0), "hot"), ((17, 0, 3), "cool"), ((26, 2.5, 3), "rainy"),
                                              ((26, 0, 63), "rainy")])
def test_classification(values, condition):
    assert weather.classify(*values) == condition


def test_real_dishes_with_weather_reasons_and_a_cache(provider, make_user):
    client = make_user()
    provider.reply = reading(26, rain=3.0)
    result = client.get("/api/suggestions")
    assert result["weather"]["condition"] == "rainy" and result["suggestions"]
    assert any("rainy" in reason for reason in result["suggestions"][0]["reasons"])
    for s in result["suggestions"]:
        dish = BY_ID[s["dish_id"]]
        assert dish["restaurant_id"] == s["restaurant_id"] and dish["price"] == s["price"] and dish["veg_type"] == "veg"
        assert s["total_for_one"] <= 500
    assert len(provider.hits) == 1 and "latitude" in provider.hits[0]
    client.get("/api/suggestions")
    assert len(provider.hits) == 1  # cached
    assert client.get("/api/cart")["items"] == []  # suggesting never adds


@pytest.mark.parametrize("failure", ["error", "slow", {"unexpected": 1}])
def test_without_weather_it_still_suggests_by_time(provider, make_user, failure):
    provider.reply = failure
    result = make_user().get("/api/suggestions")
    assert result["weather"] is None and result["suggestions"]
    assert not any("weather" in r or "rain" in r or "heat" in r for s in result["suggestions"] for r in s["reasons"])


def test_diet_allergies_budget_and_emptiness(make_user):
    for s in make_user("jain", ["dairy", "gluten"], budget=300).get("/api/suggestions")["suggestions"]:
        dish = BY_ID[s["dish_id"]]
        assert dish["veg_type"] == "veg" and dish["jain_friendly"] and not {"dairy", "gluten"} & set(dish["allergens"])
        assert s["total_for_one"] <= 300
    nothing = make_user(budget=1).get("/api/suggestions")
    assert nothing["suggestions"] == [] and nothing["note"]
    assert make_user("veg", ["kiwi"]).get("/api/suggestions")["suggestions"] == []


def test_only_open_restaurants_are_suggested_late_at_night(make_user):
    user = users.user_from_token(make_user().token)
    with clock.at("2026-01-15T04:00:00+05:30"):
        result = suggestions.suggest(user, users.restrictions_of(user))
        with db.read() as conn:
            assert all(catalog.open_now(catalog.get_restaurant_row(conn, s["restaurant_id"])) for s in result["suggestions"])
    assert result["period"] == "late_night"


def test_the_tool_and_genie_use_the_service_without_touching_the_cart(make_user):
    client = make_user("veg", ["peanut"])
    result = call(client, "get_suggestions", exclude_allergens=["dairy"])
    assert result["ok"] and result["suggestions"]
    assert not {"peanut", "dairy"} & {a for s in result["suggestions"] for a in s["allergens"]}
    turn = client.chat("suggest something", uuid.uuid4().hex)
    assert turn["tools"] == ["get_suggestions"] and client.get("/api/cart")["items"] == []
