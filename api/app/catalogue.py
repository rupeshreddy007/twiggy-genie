"""Search, menus and ETA. Always applies the caller's diet and allergens."""

import re
from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import rules
from .errors import Refusal
from .models import Cart, Dish, Restaurant, User
from .schemas import DishOut, MenuResult, RestaurantHit, RestaurantOut, SearchResult

ALLERGEN_LABEL = {"tree_nut": "tree nuts", "unknown": "unlisted allergens"}


def travel_for(user: User, r: Restaurant) -> tuple[float, int]:
    km = rules.distance_km(user.lat, user.lng, r.lat, r.lng)
    return round(km, 1), rules.travel_minutes(km)


def blocked_reasons(user: User, avoid: list[str], dish: Dish) -> list[str]:
    reasons = [f"ALLERGEN:{a}" for a in rules.allergen_hits(avoid, dish.name, dish.allergens)]
    if not rules.diet_allows(user.diet, dish.diet_class, dish.jain_ok):
        reasons.append(f"DIET:{user.diet}")
    return reasons


def dish_out(user: User, avoid: list[str], dish: Dish, travel: int) -> DishOut:
    reasons = blocked_reasons(user, avoid, dish)
    return DishOut(
        dish_id=dish.id, name=dish.name, restaurant_id=dish.restaurant_id, price=dish.price,
        diet=dish.diet_class, jain_ok=dish.jain_ok, spice_level=dish.spice_level,
        allergens=dish.allergens or [], rating=dish.rating, prep_minutes=dish.prep_minutes,
        eta_min=dish.prep_minutes + travel, allowed=not reasons, blocked_reasons=reasons,
    )


def _restaurant_fields(r: Restaurant, km: float, eta: int | None) -> dict:
    return dict(
        restaurant_id=r.id, name=r.name, cuisine=r.cuisine, rating=r.rating,
        price_band=r.price_band, is_open=r.is_open, open_hours=r.open_hours,
        distance_km=km, eta_min=eta,
    )


async def avoided_allergens(db: AsyncSession, user: User) -> list[str]:
    """Profile allergens plus any added during this cart's conversation."""
    extra = await db.scalar(
        select(Cart.extra_allergens).where(Cart.user_id == user.id, Cart.status == "open")
    )
    return list(dict.fromkeys([*user.allergens, *(extra or [])]))


_FILLER = {"a", "an", "the", "some", "please", "food", "dish", "from", "with", "and", "of", "for"}


def _words(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if w not in _FILLER]


def _matches(needles: list[str], haystack: set[str]) -> bool:
    return all(
        n in haystack or (len(n) > 3 and any(h.startswith(n) for h in haystack)) for n in needles
    )


# The dataset has no calories or portions, so what counts as light, sweet and so on is decided
# here, dish by dish, and not left to the model's taste.
STYLES = {
    "light": {"idli sambar", "rava upma", "lemon rice", "millet khichdi", "quinoa salad",
              "paneer tikka salad", "sprouts chaat", "grilled chicken bowl", "bhel puri"},
    "healthy": {"idli sambar", "millet khichdi", "quinoa salad", "paneer tikka salad",
                "sprouts chaat", "grilled chicken bowl"},
    "breakfast": {"idli sambar", "medu vada", "masala dosa", "mysore masala dosa", "rava upma",
                  "aloo paratha"},
    "sweet": {"chocolate brownie", "fruit custard", "gulab jamun", "peanut chikki", "rasmalai"},
}


def has_style(style: str, name: str) -> bool:
    """A "meal" is anything that isn't a sweet."""
    if style == "meal":
        return not has_style("sweet", name)
    return re.sub(r"\s*\(.*\)$", "", name).strip().lower() in STYLES[style]


async def search(
    db: AsyncSession,
    user: User,
    *,
    query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_min: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    style: str | None = None,
    exclude_allergens: list[str] | None = None,
    include_closed: bool = False,
    limit: int = 5,
) -> SearchResult:
    style = style if style in STYLES or style == "meal" else None
    avoid = await avoided_allergens(db, user)
    avoid = list(dict.fromkeys([*avoid, *rules.normalise_allergens(exclude_allergens or [])]))
    limit = max(1, min(limit, 10))
    needles = _words(query or "")
    cuisine_words = _words(cuisine or "")

    query_rows = await db.execute(
        select(Dish, Restaurant)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.city == user.city)
    )
    rows = query_rows.all()
    excluded: Counter[str] = Counter()
    hits: dict[str, list[DishOut]] = defaultdict(list)
    places: dict[str, tuple[Restaurant, float]] = {}
    for dish, r in rows:
        if cuisine_words and not _matches(cuisine_words, set(_words(r.cuisine))):
            continue
        if needles and not _matches(needles, set(_words(f"{dish.name} {r.name} {r.cuisine}"))):
            continue
        km, travel = travel_for(user, r)
        out = dish_out(user, avoid, dish, travel)
        reason = None
        if not r.is_open and not include_closed:
            reason = "closed"
        elif not out.allowed:
            reason = "diet" if out.blocked_reasons[0].startswith("DIET") else "allergen"
        elif veg_only and dish.diet_class != "veg":
            reason = "diet"
        elif max_price is not None and dish.price > max_price:
            reason = "price"
        elif max_eta_min is not None and out.eta_min > max_eta_min:
            reason = "eta"
        elif min_rating is not None and max(dish.rating, 0) < min_rating:
            reason = "rating"
        elif (min_spice is not None and dish.spice_level < min_spice) or (
            max_spice is not None and dish.spice_level > max_spice
        ):
            reason = "spice"
        elif style and not has_style(style, dish.name):
            reason = "style"
        if reason:
            excluded[reason] += 1
            continue
        hits[r.id].append(out)
        places[r.id] = (r, km)

    def score(d: DishOut) -> float:
        return d.rating - d.eta_min / 30

    results = []
    for rid, dishes in hits.items():
        dishes.sort(key=score, reverse=True)
        r, km = places[rid]
        results.append(
            RestaurantHit(
                **_restaurant_fields(r, km, min(d.eta_min for d in dishes)),
                matching_dishes=dishes[:3],
            )
        )
    results.sort(key=lambda h: (h.is_open, score(h.matching_dishes[0])), reverse=True)

    applied = {
        "city": user.city, "diet": user.diet, "avoiding_allergens": avoid, "query": query,
        "cuisine": cuisine, "veg_only": veg_only or None, "max_price": max_price,
        "min_rating": min_rating, "max_eta_min": max_eta_min, "min_spice": min_spice,
        "max_spice": max_spice,
    }
    # On an empty result, say what there is. Otherwise a model guesses one word after another.
    orderable = [] if hits else [
        (dish, r) for dish, r in rows if r.is_open and not blocked_reasons(user, avoid, dish)
    ]
    return SearchResult(
        available_cuisines=sorted({r.cuisine for _, r in orderable}),
        lowest_price=min((dish.price for dish, _ in orderable), default=None),
        restaurants=results[:limit],
        total_matching_dishes=sum(map(len, hits.values())),
        excluded=dict(excluded),
        applied={k: v for k, v in applied.items() if v is not None},
    )


async def menu(
    db: AsyncSession,
    user: User,
    restaurant_id: str,
    *,
    query: str | None = None,
    max_price: int | None = None,
    only_allowed: bool = False,
) -> MenuResult:
    r = await db.get(Restaurant, restaurant_id.strip().upper())
    if r is None:
        raise Refusal(
            "NOT_FOUND",
            f"There is no restaurant with id {restaurant_id}.",
            "Use search_restaurants to find one.",
        )
    avoid = await avoided_allergens(db, user)
    km, travel = travel_for(user, r)
    needles = _words(query or "")
    dishes = await db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id))
    everything = [
        dish_out(user, avoid, d, travel)
        for d in dishes
        if (not needles or _matches(needles, set(_words(d.name))))
        and (max_price is None or d.price <= max_price)
    ]
    blocked = Counter(reason for d in everything for reason in d.blocked_reasons)
    shown = [d for d in everything if d.allowed] if only_allowed else everything
    return MenuResult(
        restaurant=RestaurantOut(
            **_restaurant_fields(r, km, min((d.eta_min for d in everything), default=None))
        ),
        dishes=shown,
        blocked=dict(blocked),
    )
