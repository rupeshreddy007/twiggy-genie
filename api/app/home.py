"""The storefront: every nearby restaurant and a few shelves of dishes, safe for this user."""

import re
from collections import defaultdict

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .catalogue import _restaurant_fields, avoided_allergens, dish_out, travel_for
from .models import Dish, Restaurant, User
from .schemas import DishOut, RestaurantOut


class ShelfDish(DishOut):
    restaurant_name: str


class Storefront(RestaurantOut):
    safe_dishes: int
    from_price: int | None
    known_for: list[str]


class Home(BaseModel):
    safe_dishes: int
    fast: list[ShelfDish]
    top: list[ShelfDish]
    cheap: list[ShelfDish]
    restaurants: list[Storefront]


def base_name(name: str) -> str:
    """'Masala Dosa (Large)' and 'Masala Dosa' are one dish in two sizes."""
    return re.sub(r"\s*\(.*\)$", "", name)


def _shelf(dishes: list[ShelfDish], key, used: set[str], size: int = 10) -> list[ShelfDish]:
    """The best of each kind of dish. No kind appears on two shelves."""
    shelf = []
    for d in sorted(dishes, key=key):
        if len(shelf) == size:
            break
        if (kind := base_name(d.name)) not in used:
            used.add(kind)
            shelf.append(d)
    return shelf


async def storefront(db: AsyncSession, user: User) -> Home:
    avoid = await avoided_allergens(db, user)
    rows = await db.execute(
        select(Dish, Restaurant)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.city == user.city)
    )
    places: dict[str, Restaurant] = {}
    safe: dict[str, list[ShelfDish]] = defaultdict(list)
    for dish, r in rows:
        places[r.id] = r
        out = dish_out(user, avoid, dish, travel_for(user, r)[1])
        if out.allowed:
            safe[r.id].append(ShelfDish(**out.model_dump(), restaurant_name=r.name))

    restaurants = []
    for rid, r in places.items():
        best = sorted(safe[rid], key=lambda d: -d.rating)
        eta = min((d.eta_min for d in best), default=None)
        restaurants.append(
            Storefront(
                **_restaurant_fields(r, travel_for(user, r)[0], eta),
                safe_dishes=len(best), from_price=min((d.price for d in best), default=None),
                known_for=list(dict.fromkeys(base_name(d.name) for d in best))[:3],
            )
        )
    # Places this user can order from now come first, then the quickest good ones.
    restaurants.sort(
        key=lambda r: (not r.is_open, not r.safe_dishes, (r.eta_min or 0) / 30 - r.rating)
    )
    ready = [d for rid, found in safe.items() if places[rid].is_open for d in found]
    good, used = [d for d in ready if d.rating >= 4], set()
    fast = _shelf(good, lambda d: (d.eta_min, -d.rating), used, 8)
    top = _shelf(good, lambda d: (-d.rating, d.eta_min), used, 8)
    return Home(
        safe_dishes=len(ready), fast=fast, top=top,
        cheap=_shelf(ready, lambda d: (d.price, -d.rating), set(), 8), restaurants=restaurants,
    )
