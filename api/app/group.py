"""Group orders: the host shares a link, friends add their own dishes to the same cart.

Friends have no account. Each gets a token that can only read this one menu and change their
own lines. Their dishes are checked against their own diet and allergies, not the host's. Only
the host can preview and place, through the same ordering code as any other order.
"""

import asyncio
import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from . import ordering, rules
from .auth import RateLimit
from .catalogue import dish_out, travel_for
from .config import settings
from .db import Session
from .errors import Refusal
from .models import Cart, Dish, GroupLine, GroupMember, GroupSession, Restaurant, User
from .routes import DB, Person, _diet
from .schemas import DishOut

router = APIRouter(prefix="/api")
TTL = timedelta(hours=2)
MAX_MEMBERS = 20
join_limit = Depends(RateLimit(20))
SSE = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class OpenIn(BaseModel):
    restaurant_id: str = Field(max_length=20)


class JoinIn(BaseModel):
    name: str = Field(min_length=1, max_length=30)
    diet: str
    allergens: list[str] = Field(default_factory=list, max_length=30)


class LineIn(BaseModel):
    dish_id: str = Field(max_length=20)
    quantity: int = Field(ge=0, le=settings.max_quantity)


class Picked(BaseModel):
    dish_id: str
    name: str
    quantity: int
    line_total: int


class PersonOut(BaseModel):
    name: str
    host: bool = False
    you: bool = False
    items: list[Picked] = []
    share: int = 0


class GroupState(BaseModel):
    restaurant_id: str
    restaurant_name: str
    restaurant_open: bool
    expires_at: datetime
    status: str = Field(description="open, placed, ended or expired")
    people: list[PersonOut] = []
    total: int = 0


class MemberView(GroupState):
    me: dict = {}
    dishes: list[DishOut] = []


def _status(group: GroupSession, cart: Cart) -> str:
    if cart.status != "open":
        return "placed"
    if group.revoked_at:
        return "ended"
    return "expired" if group.expires_at <= ordering.now() else "open"


async def _state(db: AsyncSession, group: GroupSession, me: GroupMember | None = None) -> dict:
    cart = await db.get_one(Cart, group.cart_id, populate_existing=True)
    r = await db.get_one(Restaurant, group.restaurant_id)
    status = _status(group, cart)
    people: dict = {None: PersonOut(name="Host", host=True, you=me is None)}
    members = await db.scalars(
        select(GroupMember).where(GroupMember.group_id == group.id).order_by(GroupMember.created_at)
    )
    for m in members:
        people[m.id] = PersonOut(name=m.name, you=bool(me and m.id == me.id))
    if status == "open":
        own = [(ordering.Line(i.quantity), d) for i, d in await ordering._own_lines(db, cart.id)]
        for line, dish in [*own, *await ordering.group_lines(db, group)]:
            p = people[line.by.id if line.by else None]
            p.items.append(Picked(dish_id=dish.id, name=dish.name, quantity=line.quantity,
                                  line_total=dish.price * line.quantity))
            p.share += dish.price * line.quantity
    return GroupState(
        restaurant_id=r.id, restaurant_name=r.name, restaurant_open=r.is_open,
        expires_at=group.expires_at, status=status, people=list(people.values()),
        total=sum(p.share for p in people.values()),
    ).model_dump(mode="json")


def _stream(request: Request, load) -> StreamingResponse:
    """One event whenever anything about the group changes, checked each second."""

    async def stream():
        last = None
        while not await request.is_disconnected():
            async with Session() as db:
                state = await load(db)
            if state != last:
                yield f"event: group\ndata: {json.dumps(state)}\n\n"
                last = state
            if state is None or state["status"] != "open":
                return
            await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE)


# ---------------------------------------------------------------- the host


async def _hosted(db: AsyncSession, user: User) -> GroupSession | None:
    cart = await db.scalar(select(Cart).where(Cart.user_id == user.id, Cart.status == "open"))
    return await ordering.active_group(db, cart.id) if cart else None


@router.post("/group", status_code=201)
async def open_group(body: OpenIn, user: Person, db: DB):
    r = await db.get(Restaurant, body.restaurant_id.strip().upper())
    if r is None:
        raise Refusal("NOT_FOUND", "That restaurant wasn't found.")
    if not r.is_open:
        raise ordering.closed(r)
    cart = await ordering._open_cart(db, user)
    if await ordering._own_lines(db, cart.id) and cart.restaurant_id != r.id:
        other = await db.get_one(Restaurant, cart.restaurant_id)
        raise Refusal(
            "OTHER_RESTAURANT_IN_CART",
            f"Your cart already has dishes from {other.name}. Empty it to start a group order here.",
            current_restaurant_id=other.id,
        )
    # A new link replaces the old one, so a link that got out can be cut off.
    await db.execute(
        update(GroupSession)
        .where(GroupSession.cart_id == cart.id, GroupSession.revoked_at.is_(None))
        .values(revoked_at=ordering.now())
    )
    token = f"grp_{secrets.token_urlsafe(16)}"
    group = GroupSession(
        id=uuid.uuid4(), cart_id=cart.id, host_id=user.id, restaurant_id=r.id,
        token_hash=_hash(token), expires_at=ordering.now() + TTL,
    )
    db.add(group)
    cart.restaurant_id = r.id
    await db.flush()
    state = await _state(db, group)
    await db.commit()
    return {"token": token, "group": state}


@router.get("/group")
async def my_group(user: Person, db: DB):
    group = await _hosted(db, user)
    return {"group": await _state(db, group) if group else None}


@router.delete("/group", status_code=204)
async def end_group(user: Person, db: DB):
    cart = await ordering._open_cart(db, user)
    await db.execute(
        update(GroupSession)
        .where(GroupSession.cart_id == cart.id, GroupSession.revoked_at.is_(None))
        .values(revoked_at=ordering.now())
    )
    if not await ordering._own_lines(db, cart.id):
        cart.restaurant_id = None
    await db.commit()


@router.get("/group/events")
async def group_events(user: Person, request: Request, db: DB):
    group = await _hosted(db, user)
    if group is None:
        raise HTTPException(404, "You have no group order open.")
    group_id = group.id

    async def load(db):
        return await _state(db, await db.get_one(GroupSession, group_id, populate_existing=True))

    return _stream(request, load)


# ---------------------------------------------------------------- friends


async def _invited(db: AsyncSession, token: str) -> GroupSession:
    group = await db.scalar(select(GroupSession).where(GroupSession.token_hash == _hash(token)))
    if group is None:
        raise HTTPException(404, "This group order link isn't valid.")
    return group


async def _member(db: AsyncSession, token: str) -> tuple[GroupMember, GroupSession]:
    member = await db.scalar(select(GroupMember).where(GroupMember.token_hash == _hash(token)))
    if member is None:
        raise HTTPException(404, "This group order link isn't valid.")
    return member, await db.get_one(GroupSession, member.group_id, populate_existing=True)


@router.get("/g/{token}")
async def invitation(token: str, db: DB):
    """What a friend sees before joining: where the order is from and whether it is still open."""
    group = await _invited(db, token)
    state = await _state(db, group)
    return {k: state[k] for k in ("restaurant_name", "status", "expires_at")}


@router.post("/g/{token}/join", status_code=201, dependencies=[join_limit])
async def join(token: str, body: JoinIn, db: DB):
    group = await _invited(db, token)
    cart = await db.get_one(Cart, group.cart_id)
    if _status(group, cart) != "open":
        raise HTTPException(410, "This group order has closed.")
    count = await db.scalar(
        select(func.count()).select_from(GroupMember).where(GroupMember.group_id == group.id)
    )
    if count >= MAX_MEMBERS:
        raise HTTPException(409, "This group order is full.")
    name = " ".join(body.name.split())[:30]
    if not name or not all(c.isalnum() or c in " .'-" for c in name):
        raise HTTPException(400, "Use letters and numbers for your name.")
    member_token = f"gm_{secrets.token_urlsafe(24)}"
    db.add(GroupMember(
        id=uuid.uuid4(), group_id=group.id, name=name, diet=_diet(body.diet),
        allergens=rules.normalise_allergens(body.allergens), token_hash=_hash(member_token),
    ))
    await db.commit()
    return {"member_token": member_token}


async def _view(db: AsyncSession, member: GroupMember, group: GroupSession) -> dict:
    host = await db.get_one(User, group.host_id)
    r = await db.get_one(Restaurant, group.restaurant_id)
    travel = travel_for(host, r)[1]
    dishes = await db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id))
    state = await _state(db, group, member)
    return MemberView(
        **state, me={"name": member.name, "diet": member.diet, "allergens": member.allergens},
        dishes=[dish_out(member, member.allergens, d, travel) for d in dishes],
    ).model_dump(mode="json")


@router.get("/gm/{token}")
async def member_view(token: str, db: DB):
    return await _view(db, *await _member(db, token))


@router.post("/gm/{token}/items")
async def member_change(token: str, body: LineIn, db: DB):
    """A friend sets how many of one dish they want. Their own food rules decide what is allowed."""
    member, group = await _member(db, token)
    # Locking the cart row queues this behind a preview or a place that is in flight.
    cart = await db.scalar(select(Cart).where(Cart.id == group.cart_id).with_for_update())
    if _status(group, cart) != "open":
        raise HTTPException(410, "This group order has closed.")
    dish = await db.get(Dish, body.dish_id.strip().upper())
    if dish is None or dish.restaurant_id != group.restaurant_id:
        raise Refusal("NOT_FOUND", "That dish isn't on this menu.")
    line = await db.get(GroupLine, (member.id, dish.id))
    if body.quantity > 0:
        r = await db.get_one(Restaurant, group.restaurant_id, populate_existing=True)
        if not r.is_open:
            raise ordering.closed(r)
        if no := ordering.dish_problem(member, member.allergens, dish):
            raise no
        everyone = [(i, d) for i, d in await ordering._lines(db, cart.id) if d.id == dish.id]
        others = sum(i.quantity for i, _ in everyone) - (line.quantity if line else 0)
        if others + body.quantity > settings.max_quantity:
            raise Refusal(
                "QUANTITY_INVALID",
                f"One order can hold at most {settings.max_quantity} of a dish, and the group "
                f"already has {others}.",
            )
    if body.quantity == 0:
        if line:
            await db.delete(line)
    elif line:
        line.quantity = body.quantity
    else:
        db.add(GroupLine(member_id=member.id, dish_id=dish.id, quantity=body.quantity))
    await db.flush()
    view = await _view(db, member, group)
    await db.commit()
    return view


@router.get("/gm/{token}/events")
async def member_events(token: str, request: Request, db: DB):
    member, _ = await _member(db, token)
    member_id = member.id

    async def load(db):
        m = await db.get_one(GroupMember, member_id)
        return await _state(db, await db.get_one(GroupSession, m.group_id, populate_existing=True), m)

    return _stream(request, load)
