"""What Genie knows about a person: habits worked out from orders, and notes they told him.

Habits are computed each time, never stored. Notes are visible to the person, who can delete them.
Neither can loosen a food rule: those live in the profile and are enforced by the ordering service.
"""

import uuid
from collections import Counter
from datetime import timedelta
from statistics import median
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .home import base_name
from .models import Dish, Memory, Order, OrderItem, Restaurant, User
from .ordering import now

INDIA = ZoneInfo("Asia/Kolkata")
MAX_NOTES = 20
MEALS = [(4, "late-night"), (11, "breakfast"), (16, "lunch"), (19, "evening snack"),
         (24, "dinner")]


class Note(BaseModel):
    id: uuid.UUID
    text: str


class Persona(BaseModel):
    orders: int
    bond: str  # new, friend or old_friend
    habits: list[str]
    notes: list[Note]
    favourite: str | None
    greeting: str


def meal(hour: int) -> str:
    return next(name for end, name in MEALS if hour < end)


async def notes(db: AsyncSession, user: User) -> list[Note]:
    rows = await db.scalars(
        select(Memory).where(Memory.user_id == user.id).order_by(Memory.created_at.desc())
    )
    return [Note(id=m.id, text=m.text) for m in rows]


async def remember(db: AsyncSession, user: User, text: str) -> Note | None:
    """Saves one note. Returns None if it is empty or already known."""
    text = " ".join(text.split())[:120].strip()
    known = await notes(db, user)
    if len(text) < 4 or any(n.text.casefold() == text.casefold() for n in known):
        return None
    if len(known) >= MAX_NOTES:
        await db.execute(delete(Memory).where(Memory.id == known[-1].id))
    note = Memory(id=uuid.uuid4(), user_id=user.id, text=text)
    db.add(note)
    await db.commit()
    return Note(id=note.id, text=text)


async def persona(db: AsyncSession, user: User) -> Persona:
    rows = (
        await db.execute(
            select(Order.id, Order.total, Order.placed_at, OrderItem.name, OrderItem.quantity,
                   Dish.spice_level, Restaurant.cuisine)
            .join(OrderItem, OrderItem.order_id == Order.id)
            .join(Dish, Dish.id == OrderItem.dish_id)
            .join(Restaurant, Restaurant.id == Order.restaurant_id)
            .where(Order.user_id == user.id, Order.cancelled_at.is_(None),
                   Order.placed_at > func.now() - timedelta(days=180))
        )
    ).all()
    orders = {r.id: r for r in rows}
    count = len(orders)
    dishes = Counter()
    for r in rows:
        dishes[base_name(r.name)] += 1
    favourite = dishes.most_common(1)[0][0] if dishes and dishes.most_common(1)[0][1] > 1 else None

    habits = []
    if favourite:
        habits.append(f"Keeps coming back to {favourite}")
    if count >= 3:  # fewer than three orders is chance, not a habit
        cuisine, times = Counter(o.cuisine for o in orders.values()).most_common(1)[0]
        if times * 2 >= count:
            habits.append(f"Mostly orders {cuisine} food")
        spice = sum(r.spice_level for r in rows) / len(rows)
        if spice >= 3:
            habits.append("Likes it spicy")
        elif spice <= 1.5:
            habits.append("Prefers mild food")
        habits.append(f"Usually spends about ₹{round(median(o.total for o in orders.values()), -1):,.0f}")
        time, times = Counter(
            meal(o.placed_at.astimezone(INDIA).hour) for o in orders.values()
        ).most_common(1)[0]
        if times * 2 >= count:
            habits.append(f"Tends to order at {time} time")

    bond = "old_friend" if count >= 5 else "friend" if count else "new"
    return Persona(
        orders=count, bond=bond, habits=habits, notes=await notes(db, user), favourite=favourite,
        greeting=_greeting(user, bond, favourite, meal(now().astimezone(INDIA).hour)),
    )


def _greeting(user: User, bond: str, favourite: str | None, time: str) -> str:
    if user.language == "hinglish":
        if bond == "new":
            return "Aah, finally bahar! Main Genie hoon. Batao, aaj kya khaana hai?"
        if favourite:
            return f"Aap aa gaye! {favourite} phir se, ya aaj kuch naya?"
        return "Wapas aa gaye! Aaj kya mann hai?"
    if bond == "new":
        return "Ahh, fresh air! I'm Genie. Tell me what you're hungry for and I'll find it."
    if favourite:
        return f"There you are! {favourite} again, or shall we try something new?"
    return f"Good to see you again. Any {time} plans?"
