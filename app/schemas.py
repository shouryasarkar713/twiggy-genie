"""Typed output schemas of the MCP tools."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

Status = Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]


class ToolError(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = {}


class Envelope(BaseModel):
    ok: bool = True
    error: ToolError | None = None


class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int
    total_for_one: int
    safe_for_you: bool
    unsafe_reasons: list[str]


class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    open_hours: str
    is_open: bool
    distance_km: float
    travel_minutes: int


class RestaurantResult(Restaurant):
    fastest_eta_minutes: int
    cheapest_price: int
    matching_dish_count: int
    matching_dishes: list[Dish]


class SearchResult(Envelope):
    restaurants: list[RestaurantResult] = []
    note: str | None = None  # why nothing matched


class MenuResult(Envelope):
    restaurant: Restaurant | None = None
    dishes: list[Dish] = []


class CartItem(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    safe_for_you: bool
    unsafe_reasons: list[str]


class Cart(BaseModel):
    version: int
    restaurant: Restaurant | None
    items: list[CartItem]
    subtotal: int
    delivery_fee: int
    platform_fee: int
    gst: int
    total: int
    eta_minutes: int
    default_budget: int
    warnings: list[str]


class CartResult(Envelope):
    cart: Cart | None = None


class Preview(BaseModel):
    confirmation_id: str
    expires_in_seconds: int
    cart: Cart
    delivery_address: str
    needs_reconfirmation: bool
    reconfirmation_reasons: list[str]
    next_step: str


class PreviewResult(Envelope):
    preview: Preview | None = None


class OrderItem(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    veg_type: str
    allergens: list[str]


class Event(BaseModel):
    status: Status
    at: float


class Order(BaseModel):
    id: str
    status: Status
    restaurant_id: str
    restaurant_name: str
    items: list[OrderItem]
    subtotal: int
    delivery_fee: int
    platform_fee: int
    gst: int
    total: int
    eta_minutes: int
    minutes_remaining: int
    address: str
    placed_at: float
    cancel_reason: str | None
    cancellable: bool
    timeline: list[Event]


class OrderResult(Envelope):
    order: Order | None = None


class HistoryResult(Envelope):
    orders: list[Order] = []


class GroupResult(Envelope):
    group: dict | None = None  # see app/services/group_orders.view


class SuggestionResult(Envelope):
    period: str = ""
    local_time: str = ""
    timezone: str = ""
    city: str = ""
    weather: dict | None = None      # a real reading, or null
    suggestions: list[dict] = []     # real dishes with restaurant, price and reasons
    note: str | None = None
