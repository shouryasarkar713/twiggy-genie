"""Availability: the is_open flag and IST hours must both allow it, checked again at order time."""
import pytest
from helpers import RESTAURANTS, call, dish

from app import clock, pricing


@pytest.mark.parametrize("opens,closes,time,expected", [
    ("10:00", "23:00", "09:59", False), ("10:00", "23:00", "10:00", True), ("10:00", "23:00", "23:00", False),
    ("18:00", "02:00", "01:59", True), ("18:00", "02:00", "02:00", False), ("18:00", "02:00", "12:00", False),
    ("", "", "12:00", False), ("10:00", "10:00", "12:00", False), ("ten", "23:00", "12:00", False),
])
def test_hours(opens, closes, time, expected):
    with clock.at(f"2026-01-15T{time}:00"):
        assert pricing.is_open(1, opens, closes) is expected
        assert pricing.is_open(0, opens, closes) is False  # the flag always wins


def test_other_time_zones_are_converted_to_ist():
    with clock.at("2026-01-15T07:00:00+00:00"):  # 12:30 IST
        assert pricing.is_open(1, "12:00", "13:00")


def test_production_ignores_the_frozen_clock(monkeypatch):
    monkeypatch.setenv("TWIGGY_NOW", "2000-01-01T12:00:00")
    monkeypatch.setenv("TWIGGY_ENV", "production")
    assert clock.now().year > 2000


def test_restaurant_that_closed_after_the_preview_takes_no_order(make_user):
    client = make_user(budget=1500)
    food = dish(veg_type="veg", price=lambda p: p < 200)
    assert call(client, "add_to_cart", dish_id=food["id"])["ok"]
    confirmation = call(client, "preview_order")["preview"]["confirmation_id"]
    with clock.at("2026-01-15T23:30:00"):
        assert call(client, "place_order", confirmation_id=confirmation)["error"]["code"] == "RESTAURANT_CLOSED"
        found = call(client, "search_restaurants", limit=20)["restaurants"]
        assert all(r["is_open"] and RESTAURANTS[r["id"]]["open_hours"] != "10:00-23:00" for r in found)
    assert client.get("/api/orders")["orders"] == []
