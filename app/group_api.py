"""REST routes for shared-link group orders (/api/group-orders).

A request is made either by the host (their normal bearer token) or by a participant, whose
token from joining goes in the X-Participant-Token header. Tokens never appear in a URL; the
invitation travels in the page's URL fragment, which browsers do not send to the server."""
from __future__ import annotations

import hashlib
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Path, Response
from pydantic import Field

from .api import Allergen, Body, IdempotencyKey, current_user, once
from .config import settings
from .errors import TwiggyError
from .limits import client_ip, limit_attempts
from .services import group_orders as groups

LineId = Annotated[int, Path(ge=1, le=2**63 - 1)]
router = APIRouter(prefix="/api/group-orders")


def caller(request: Request, authorization: str = Header(default=""), x_participant_token: str = Header(default="")) -> dict:
    """Who is asking: {"token": ...} for a guest, {"user": ...} for an account."""
    if x_participant_token:
        # by address first: made-up tokens must neither go unlimited nor each get a bucket of their own.
        # A whole group polling from one network stays well inside this.
        limit_attempts(f"group-address:{client_ip(request)}", 1200)
        limit_attempts(f"group-member:{x_participant_token[-24:]}", 240)
        return {"token": x_participant_token}
    user = current_user(authorization)
    limit_attempts(f"group-user:{user['id']}", 240)
    return {"user": user}


def _actor(who: dict) -> str:
    """Whose keys these are. A guest has no account; only a hash of their token is kept."""
    return who["user"]["id"] if "user" in who else "guest:" + hashlib.sha256(who["token"].encode()).hexdigest()


Money = Annotated[int | None, Field(default=None, ge=1, le=1_000_000)]


class Create(Body):
    restaurant_id: str
    max_total: Money
    per_person_limit: Money


class Join(Body):
    invite: str = Field(min_length=10, max_length=100)
    name: str = Field(min_length=1, max_length=40)
    diet: str = "nonveg"
    allergens: list[Allergen] = Field(default=[], max_length=20)
    budget_limit: Money


class Me(Body):
    diet: str | None = None
    allergens: list[Allergen] | None = Field(default=None, max_length=20)
    budget_limit: Money


class Item(Body):
    dish_id: str
    quantity: int = 1


class Amount(Body):
    quantity: int


class Confirm(Body):
    confirmation_id: str
    reconfirmation_id: str | None = None


@router.post("", status_code=201)
def create(body: Create, user: dict = Depends(current_user)):
    limit_attempts(f"group-create:{user['id']}", 20, window=3600)
    return groups.create(user, body.restaurant_id, max_total=body.max_total, per_person_limit=body.per_person_limit)


@router.get("")
def mine(user: dict = Depends(current_user)):
    return {"groups": groups.mine(user)}


@router.post("/join", status_code=201)
def join(body: Join, request: Request):
    limit_attempts(f"group-join:{client_ip(request)}", settings.group_joins_per_minute)
    return groups.join(body.invite, body.name, diet=body.diet, allergens=body.allergens, budget_limit=body.budget_limit)


@router.get("/{group_id}")
def read(group_id: str, who: dict = Depends(caller)):
    return groups.view(group_id, **who)


@router.get("/{group_id}/menu")
def menu(group_id: str, who: dict = Depends(caller)):
    return {"dishes": groups.menu(group_id, **who)}


@router.patch("/{group_id}/me")
def update_me(group_id: str, body: Me, who: dict = Depends(caller)):
    groups.update_me(group_id, body.model_dump(exclude_unset=True), **who)
    return groups.view(group_id, **who)


@router.post("/{group_id}/items", status_code=201)
def add(group_id: str, body: Item, response: Response, key: IdempotencyKey = None, who: dict = Depends(caller)):
    def work() -> dict:
        groups.add_item(group_id, body.dish_id, body.quantity, **who)
        return {"added": True}

    once(_actor(who), "group_add_item", key, {"group_id": group_id, **body.model_dump()}, response, work)
    return groups.view(group_id, **who)  # the group as it is now: others may have added to it since


@router.put("/{group_id}/items/{line_id}")
def change(group_id: str, line_id: LineId, body: Amount, who: dict = Depends(caller)):
    groups.set_quantity(group_id, line_id, body.quantity, **who)
    return groups.view(group_id, **who)


@router.delete("/{group_id}/items/{line_id}")
def remove(group_id: str, line_id: LineId, who: dict = Depends(caller)):
    groups.remove_item(group_id, line_id, **who)
    return groups.view(group_id, **who)


@router.put("/{group_id}/items/{line_id}/me")
def eat_too(group_id: str, line_id: LineId, who: dict = Depends(caller)):
    groups.set_sharing(group_id, line_id, True, **who)
    return groups.view(group_id, **who)


@router.delete("/{group_id}/items/{line_id}/me")
def not_eating(group_id: str, line_id: LineId, who: dict = Depends(caller)):
    groups.set_sharing(group_id, line_id, False, **who)
    return groups.view(group_id, **who)


@router.post("/{group_id}/leave")
def leave(group_id: str, who: dict = Depends(caller)):
    groups.leave(group_id, **who)
    return {"left": True}


def host(authorization: str = Header(default=""), x_participant_token: str = Header(default="")) -> dict:
    if x_participant_token:  # a guest token never grants host powers, whoever else is signed in
        raise TwiggyError("NOT_HOST", "Only the host can do that.", 403)
    return current_user(authorization)


@router.delete("/{group_id}/members/{member_id}")
def remove_member(group_id: str, member_id: str, user: dict = Depends(host)):
    groups.remove_member(user, group_id, member_id)
    return groups.view(group_id, user=user)


@router.post("/{group_id}/invite")
def invite(group_id: str, user: dict = Depends(host)):
    return {"invite": groups.new_invite(user, group_id)}


@router.post("/{group_id}/close")
def close(group_id: str, user: dict = Depends(host)):
    groups.close(user, group_id)
    return groups.view(group_id, user=user)


@router.post("/{group_id}/reopen")
def reopen(group_id: str, user: dict = Depends(host)):
    token = groups.reopen(user, group_id)
    return {"invite": token, "group": groups.view(group_id, user=user)}


@router.post("/{group_id}/preview")
def preview(group_id: str, user: dict = Depends(host)):
    return groups.preview(user, group_id)


@router.post("/{group_id}/confirm")
def confirm(group_id: str, body: Confirm, response: Response, key: IdempotencyKey = None, user: dict = Depends(host)):
    return once(user["id"], "group_confirm", key, {"group_id": group_id, **body.model_dump()}, response,
                lambda: groups.confirm(user, group_id, body.confirmation_id, body.reconfirmation_id))


@router.post("/{group_id}/cancel")
def cancel(group_id: str, user: dict = Depends(host)):
    groups.cancel(user, group_id)
    return groups.view(group_id, user=user)


@router.get("/{group_id}/attribution/{order_id}")
def attribution(group_id: str, order_id: str, user: dict = Depends(host)):
    return {"lines": groups.attribution(user, order_id)}
