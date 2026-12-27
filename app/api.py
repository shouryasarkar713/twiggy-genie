"""REST API. It calls the same services as the MCP tools, so the same rules apply."""
from __future__ import annotations

import asyncio
import json
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import db, rules
from .config import settings
from .errors import TwiggyError
from .limits import client_ip, limit_attempts
from .services import cart, catalog, idempotency, orders, suggestions, users

router = APIRouter(prefix="/api")

def current_user(authorization: str = Header(default="")) -> dict:
    scheme, _, token = authorization.partition(" ")
    return users.user_from_token(token.strip() if scheme.lower() == "bearer" else None)


IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", description="The same value on a retry returns the original result")]


def once(actor_id: str, operation: str, key: str | None, payload: dict, response: Response, work) -> dict:
    """A REST write that is safe to repeat; the header says when the answer is a repeat of the first one."""
    result, replayed = idempotency.run(actor_id, f"rest:{operation}", key, payload, work)
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result


def _is_text(value) -> bool:
    if isinstance(value, str):
        return not any("\ud800" <= c <= "\udfff" for c in value)
    if isinstance(value, dict):
        return all(_is_text(x) for pair in value.items() for x in pair)
    return all(_is_text(x) for x in value) if isinstance(value, list) else True


class TextOnly(BaseModel):
    """Rejects lone surrogates, which JSON can carry but neither SQLite nor UTF-8 responses can."""

    @model_validator(mode="before")
    @classmethod
    def valid_unicode(cls, data):
        if not _is_text(data):
            raise ValueError("text must be valid Unicode")
        return data


class Body(TextOnly):
    model_config = ConfigDict(extra="forbid")


Allergen = Annotated[str, Field(max_length=40)]


class Register(Body):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=1, max_length=80)
    city: str
    address: str | None = Field(default=None, max_length=200)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    diet: str = "nonveg"
    allergens: list[Allergen] = Field(default=[], max_length=20)
    budget: int = 500


class Login(Body):
    email: str = Field(max_length=200)
    password: str = Field(max_length=128)


class Profile(Body):
    name: str | None = Field(default=None, max_length=80)
    diet: str | None = None
    allergens: list[Allergen] | None = Field(default=None, max_length=20)
    budget: int | None = None
    city: str | None = None
    address: str | None = Field(default=None, max_length=200)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


class EvalToken(TextOnly):
    """The contract of the hidden tests. Unknown extra keys are ignored on purpose."""
    diet: str
    allergens: list[Allergen] = Field(default=[], max_length=20)
    city: str
    budget: int = 500


class CartAdd(Body):
    dish_id: str
    quantity: int = 1
    replace_other_restaurant: bool = False


class Quantity(Body):
    quantity: int


class PreviewBody(Body):
    max_total: int | None = None
    accept_over_budget: bool = False


class PlaceBody(Body):
    confirmation_id: str
    reconfirmation_id: str | None = None


class CancelBody(Body):
    reason: str = Field(default="", max_length=200)


# --- auth and profile -------------------------------------------------------
@router.post("/auth/register", status_code=201)
def register(body: Register, request: Request):
    limit_attempts(f"register:{client_ip(request)}", settings.registrations_per_hour, window=3600)
    user = users.create_user(**body.model_dump())
    return {"token": users.issue_token(user["id"]), "user": user}


@router.post("/auth/login")
def login(body: Login, request: Request):
    limit_attempts(f"login-address:{client_ip(request)}", 30, window=300)  # many accounts, one caller
    limit_attempts(f"login:{client_ip(request)}:{body.email.lower()}")
    limit_attempts(f"login-account:{body.email.lower()}", 30, window=300)  # whatever address it comes from
    user = users.authenticate(body.email, body.password)
    return {"token": users.issue_token(user["id"]), "user": user}


@router.post("/eval/token")
def eval_token(body: EvalToken, request: Request):
    """Create a fresh user with this profile and return its MCP bearer token."""
    if not settings.eval_token_enabled:
        raise TwiggyError("NOT_FOUND", "Not found.", 404)
    limit_attempts(f"eval:{client_ip(request)}", settings.eval_tokens_per_minute)
    user = users.create_user(email=None, password=None, name="Evaluation user", diet=body.diet, allergens=body.allergens,
                             budget=body.budget, city=body.city)
    return {"token": users.issue_token(user["id"])}


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return user


@router.patch("/me")
def update_me(body: Profile, user: dict = Depends(current_user)):
    return users.update_profile(user["id"], body.model_dump(exclude_unset=True))


@router.get("/cities")
def cities():
    with db.read() as conn:
        return {"cities": sorted(users.cities(conn))}


@router.get("/suggestions")
def suggested(user: dict = Depends(current_user), limit: int = 6):
    return suggestions.suggest(user, users.restrictions_of(user), limit=limit)


# --- restaurants ------------------------------------------------------------
@router.get("/restaurants")
def restaurants(user: dict = Depends(current_user), query: str = "", cuisine: str | None = None, veg_only: bool = False,
                max_price: int | None = None, min_rating: float | None = None, max_eta_minutes: int | None = None,
                dish_query: str = "", min_spice_level: int | None = None, max_total: int | None = None,
                include_closed: bool = False, sort_by: str = "relevance", limit: int = 20):
    return {"restaurants": catalog.search(
        user, users.restrictions_of(user), query=query, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
        min_rating=min_rating, max_eta_minutes=max_eta_minutes, dish_query=dish_query, min_spice_level=min_spice_level,
        max_total=max_total, include_closed=include_closed, sort_by=sort_by, limit=limit)}


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user: dict = Depends(current_user), only_safe: bool = False, query: str = ""):
    out = catalog.menu(user, users.restrictions_of(user), restaurant_id, only_safe=only_safe, query=query)
    with db.read() as conn:
        out["restaurant"]["description"] = rules.clean_description(catalog.get_restaurant_row(conn, restaurant_id)["description"])
    return out


@router.get("/dishes/{dish_id}")
def dish(dish_id: str, user: dict = Depends(current_user)):
    with db.read() as conn:
        found = catalog.get_dish(conn, dish_id)
        km = catalog.distance_for(user, catalog.get_restaurant_row(conn, found["restaurant_id"]))
    return catalog.dish_view(found, users.restrictions_of(user), km)


# --- cart -------------------------------------------------------------------
@router.get("/cart")
def view_cart(user: dict = Depends(current_user)):
    return cart.view(user)


@router.post("/cart/items")
def add_item(body: CartAdd, response: Response, key: IdempotencyKey = None, user: dict = Depends(current_user)):
    return once(user["id"], "add_to_cart", key, body.model_dump(), response, lambda: cart.add(
        user, body.dish_id, body.quantity, replace_other_restaurant=body.replace_other_restaurant))


@router.put("/cart/items/{dish_id}")
def set_item(dish_id: str, body: Quantity, response: Response, key: IdempotencyKey = None, user: dict = Depends(current_user)):
    return once(user["id"], "update_cart_item", key, {"dish_id": dish_id, **body.model_dump()}, response,
                lambda: cart.set_quantity(user, dish_id, body.quantity))


@router.delete("/cart")
def clear_cart(response: Response, key: IdempotencyKey = None, user: dict = Depends(current_user)):
    return once(user["id"], "clear_cart", key, {}, response, lambda: cart.clear(user))


# --- orders -----------------------------------------------------------------
@router.post("/orders/preview")
def preview(body: PreviewBody, user: dict = Depends(current_user)):
    return orders.preview(user, max_total=body.max_total, accept_over_budget=body.accept_over_budget)


@router.post("/orders", status_code=201)
def place(body: PlaceBody, response: Response, key: IdempotencyKey = None, user: dict = Depends(current_user)):
    return once(user["id"], "place_order", key, body.model_dump(), response,
                lambda: orders.place(user, body.confirmation_id, body.reconfirmation_id))


@router.get("/orders")
def list_orders(user: dict = Depends(current_user), limit: int = 20):
    return {"orders": orders.history(user, max(1, min(limit, 50)))}


@router.get("/orders/{order_id}")
def get_order(order_id: str, user: dict = Depends(current_user)):
    return orders.get(user, order_id)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, body: CancelBody, response: Response, key: IdempotencyKey = None, user: dict = Depends(current_user)):
    return once(user["id"], "cancel_order", key, {"order_id": order_id, **body.model_dump()}, response,
                lambda: orders.cancel(user, order_id, body.reason))


@router.get("/orders/{order_id}/events")
async def order_events(order_id: str, user: dict = Depends(current_user)):
    """Server-sent events: one message per status change until the order is finished."""
    await asyncio.to_thread(orders.get, user, order_id)  # 404 before the stream starts

    async def stream():
        last = None
        while True:
            order = await asyncio.to_thread(orders.get, user, order_id)
            now = (order["status"], order.get("minutes_remaining"))
            if now != last:
                last = now
                yield f"data: {json.dumps(order)}\n\n"
            if order["status"] in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# --- retired: code-based group carts ----------------------------------------
# Anyone who learned a code could read members' names and add dishes. Shared-link groups (/api/group-orders) replace
# them; the old tables are left in place.
@router.api_route("/groups", methods=["GET", "POST"], include_in_schema=False)
@router.api_route("/groups/{rest:path}", methods=["GET", "POST"], include_in_schema=False)
def retired_groups(rest: str = ""):
    raise TwiggyError("GROUP_API_RETIRED", "Code-based groups were retired. Use /api/group-orders.", 410)
