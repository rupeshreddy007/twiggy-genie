"""Help after ordering: report a problem with an order, and rate it.

A report is stored for a person at Twiggy to answer. Nothing here moves money: refunds only
happen through cancelling, in the ordering service.
"""

import secrets
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import ordering
from .auth import current_user
from .db import get_session
from .errors import Refusal
from .models import Order, OrderItem, OrderRating, SupportTicket, User

router = APIRouter(prefix="/api")
DB = Annotated[AsyncSession, Depends(get_session)]
Me = Annotated[User, Depends(current_user)]

AFTER_DELIVERY = {"missing_item", "wrong_item", "quality"}
REPORT_WINDOW = timedelta(hours=48)
RECEIVED = "We have your report. Our support team replies here, usually within a day."


class IssueIn(BaseModel):
    order_id: str | None = Field(None, max_length=40)
    kind: Literal["late", "missing_item", "wrong_item", "quality", "payment", "other"]
    message: str = Field("", max_length=500)
    dish_ids: list[str] = Field(default_factory=list, max_length=20)


class TicketOut(BaseModel):
    ticket_id: str
    order_id: str | None
    kind: str
    message: str
    items: list[str]
    status: str
    reply: str
    created_at: datetime


class RatingIn(BaseModel):
    stars: int = Field(ge=1, le=5)
    comment: str | None = Field(None, max_length=300)


def _out(t: SupportTicket) -> TicketOut:
    return TicketOut(
        ticket_id=t.id, order_id=t.order_id, kind=t.kind, message=t.message, items=t.items,
        status=t.status, reply=t.reply or RECEIVED, created_at=t.created_at,
    )


async def _order(db: AsyncSession, user: User, order_id: str) -> tuple[Order, str]:
    order = await db.scalar(
        select(Order).where(Order.id == order_id.strip(), Order.user_id == user.id)
    )
    if order is None:
        raise Refusal("ORDER_NOT_FOUND", "That order wasn't found.")
    return order, ordering.timeline(order, ordering.now())[-1].status


@router.post("/issues", status_code=201)
async def report(body: IssueIn, user: Me, db: DB) -> TicketOut:
    message, names = " ".join(body.message.split()), []
    if body.order_id is None:
        if body.kind != "other" or not message:
            raise Refusal("ORDER_NEEDED", "Choose the order this is about, or tell us what's wrong.")
    else:
        order, status = await _order(db, user, body.order_id)
        if body.kind in AFTER_DELIVERY:
            if status != "DELIVERED":
                raise Refusal("NOT_DELIVERED", "You can report this once the order has arrived.")
            if ordering.now() - order.delivered_at > REPORT_WINDOW:
                raise Refusal("TOO_LATE_TO_REPORT", "Problems can be reported for 48 hours after "
                              "delivery. Write to us under Something else if you still need help.")
        if body.kind == "late" and status in ("DELIVERED", "CANCELLED"):
            raise Refusal("ORDER_FINISHED", "That order is already finished.")
        ordered = await db.scalars(select(OrderItem).where(OrderItem.order_id == order.id))
        by_id = {i.dish_id: i.name for i in ordered}
        names = [by_id[d] for d in dict.fromkeys(body.dish_ids) if d in by_id]
        if body.kind in ("missing_item", "wrong_item") and not names:
            raise Refusal("ITEMS_NEEDED", "Choose which dishes this is about.")
        same = await db.scalar(
            select(SupportTicket).where(
                SupportTicket.order_id == order.id, SupportTicket.kind == body.kind,
                SupportTicket.status == "open",
            )
        )
        if same:  # a second tap on the same problem shows the first report, not a duplicate
            return _out(same)
    waiting = await db.scalar(
        select(func.count()).select_from(SupportTicket)
        .where(SupportTicket.user_id == user.id, SupportTicket.status == "open")
    )
    if waiting >= 20:
        raise Refusal("TOO_MANY_REPORTS", "You have many open reports. We'll answer those first.")
    ticket = SupportTicket(
        id=f"tkt_{secrets.token_hex(5)}", user_id=user.id, order_id=body.order_id and order.id,
        kind=body.kind, message=message, items=names,
    )
    db.add(ticket)
    await db.commit()
    await db.refresh(ticket)
    return _out(ticket)


@router.get("/issues")
async def reports(user: Me, db: DB) -> list[TicketOut]:
    tickets = await db.scalars(
        select(SupportTicket).where(SupportTicket.user_id == user.id)
        .order_by(SupportTicket.created_at.desc()).limit(30)
    )
    return [_out(t) for t in tickets]


@router.post("/orders/{order_id}/rating")
async def rate(order_id: str, body: RatingIn, user: Me, db: DB):
    order, status = await _order(db, user, order_id)
    if status != "DELIVERED":
        raise Refusal("NOT_DELIVERED", "You can rate an order once it has arrived.")
    rating = await db.get(OrderRating, order.id) or OrderRating(order_id=order.id)
    rating.stars, rating.comment = body.stars, " ".join((body.comment or "").split()) or None
    db.add(rating)
    await db.commit()
    return await ordering.track_order(db, user, order.id)
