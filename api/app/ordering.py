"""Carts, confirmations and orders. Every way of ordering goes through this file.

Diet, allergen and open-restaurant checks run at add, preview and place, because the
profile, the cart or the restaurant can change between those steps.
"""

import hashlib
import json
import math
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from . import rules
from .catalogue import ALLERGEN_LABEL, travel_for
from .config import settings
from .errors import Refusal
from .models import Cart, CartItem, Confirmation, Dish, Order, OrderItem, Restaurant, User
from .schemas import (
    BudgetInfo,
    CartIssue,
    CartLine,
    CartOut,
    CartRestaurant,
    CartResult,
    OrderLine,
    OrderResult,
    PreviewResult,
    StatusAt,
)

DIET_LABEL = {"veg": "veg", "jain": "Jain", "eggetarian": "eggetarian", "nonveg": "non-veg"}
Lines = list[tuple[CartItem, Dish]]


def now() -> datetime:
    return datetime.now(UTC)


def rupees(amount: int) -> str:
    return f"₹{amount:,}"


# ---------------------------------------------------------------- shared checks


def dish_problem(user: User, avoid: list[str], dish: Dish) -> Refusal | None:
    """The diet and allergen rules (G1, G2, G5). There is no override."""
    hits = rules.allergen_hits(avoid, dish.name, dish.allergens)
    if hits == ["unknown"]:
        return Refusal(
            "ALLERGEN_UNKNOWN",
            f"{dish.name} has no allergen information, so it can't be ordered with your allergies.",
            "Offer a different dish.",
            dish_id=dish.id,
        )
    if hits:
        names = " and ".join(ALLERGEN_LABEL.get(a, a) for a in hits)
        return Refusal(
            "ALLERGEN_CONFLICT",
            f"{dish.name} contains {names}, which you're allergic to, so it can't be ordered.",
            "There is no override. Offer a different dish.",
            dish_id=dish.id, allergens=hits,
        )
    if not rules.diet_allows(user.diet, dish.diet_class, dish.jain_ok):
        return Refusal(
            "DIET_CONFLICT",
            f"{dish.name} doesn't fit your {DIET_LABEL[user.diet]} diet, so it can't be ordered.",
            "There is no override. Offer a different dish.",
            dish_id=dish.id, diet=user.diet,
        )
    return None


def closed(r: Restaurant) -> Refusal:
    return Refusal(
        "RESTAURANT_CLOSED",
        f"{r.name} is closed and can't take orders right now.",
        "Offer a different restaurant.",
        restaurant_id=r.id,
    )


def cart_hash(restaurant_id: str, lines: Lines, address: dict) -> str:
    facts = [restaurant_id, sorted((d.id, i.quantity, d.price) for i, d in lines), address]
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()


def address_of(user: User) -> dict:
    return {"text": user.address, "city": user.city, "lat": user.lat, "lng": user.lng}


# ---------------------------------------------------------------- cart


async def _open_cart(db: AsyncSession, user: User) -> Cart:
    """The user's open cart, created if needed and locked until the transaction ends."""
    await db.execute(
        insert(Cart)
        .values(user_id=user.id, status="open", extra_allergens=[])
        .on_conflict_do_nothing(index_elements=["user_id"], index_where=Cart.status == "open")
    )
    return (
        await db.scalars(
            select(Cart)
            .where(Cart.user_id == user.id, Cart.status == "open")
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).one()


async def _lines(db: AsyncSession, cart_id) -> Lines:
    rows = await db.execute(
        select(CartItem, Dish)
        .join(Dish, CartItem.dish_id == Dish.id)
        .where(CartItem.cart_id == cart_id)
        .order_by(CartItem.created_at, Dish.id)
        .execution_options(populate_existing=True)
    )
    return [(i, d) for i, d in rows]


async def _describe(db: AsyncSession, user: User, cart: Cart | None) -> CartOut:
    if cart is None:
        return CartOut()
    lines = await _lines(db, cart.id)
    if not lines:
        return CartOut(extra_allergens=cart.extra_allergens)
    r = await db.get_one(Restaurant, cart.restaurant_id)
    avoid = [*user.allergens, *cart.extra_allergens]
    issues = []
    if not r.is_open:
        no = closed(r)
        issues.append(CartIssue(dish_id=None, code=no.code, message=no.message))
    for _, dish in lines:
        if no := dish_problem(user, avoid, dish):
            issues.append(CartIssue(dish_id=dish.id, code=no.code, message=no.message))
    return CartOut(
        restaurant=CartRestaurant(restaurant_id=r.id, name=r.name, is_open=r.is_open),
        items=[
            CartLine(
                dish_id=d.id, name=d.name, quantity=i.quantity, unit_price=d.price,
                line_total=d.price * i.quantity, spice_level=d.spice_level,
            )
            for i, d in lines
        ],
        total=sum(d.price * i.quantity for i, d in lines),
        eta_min=max(d.prep_minutes for _, d in lines) + travel_for(user, r)[1],
        extra_allergens=cart.extra_allergens,
        issues=issues,
    )


async def remember_allergens(db: AsyncSession, user: User, words: list[str] | None) -> None:
    """Allergies mentioned in conversation stick to the cart. They can be added, never removed."""
    names = [a for a in rules.normalise_allergens(words or []) if a not in user.allergens]
    if names:
        cart = await _open_cart(db, user)
        cart.extra_allergens = list(dict.fromkeys([*cart.extra_allergens, *names]))
        await db.commit()


async def view_cart(db: AsyncSession, user: User) -> CartResult:
    cart = await db.scalar(select(Cart).where(Cart.user_id == user.id, Cart.status == "open"))
    return CartResult(cart=await _describe(db, user, cart))


async def add_to_cart(
    db: AsyncSession,
    user: User,
    dish_id: str,
    quantity: int = 1,
    mode: str = "add",
    replace_cart: bool = False,
    exclude_allergens: list[str] | None = None,
) -> CartResult:
    if mode not in ("add", "set"):
        raise Refusal("INVALID_INPUT", "mode must be 'add' or 'set'.")
    if not 0 <= quantity <= settings.max_quantity or (mode == "add" and quantity == 0):
        raise Refusal(
            "QUANTITY_INVALID",
            f"You can order between 1 and {settings.max_quantity} of a dish.",
            "Use quantity 0 with mode 'set' to remove a dish.",
        )
    dish = await db.get(Dish, dish_id.strip().upper())
    if dish is None:
        raise Refusal(
            "NOT_FOUND", f"There is no dish with id {dish_id}.", "Use get_menu to find dish ids."
        )
    # Saved before any refusal, so an allergy that was mentioned is never forgotten.
    await remember_allergens(db, user, exclude_allergens)
    r = await db.get_one(Restaurant, dish.restaurant_id)
    cart = await _open_cart(db, user)
    lines = await _lines(db, cart.id)
    current = next((i for i, d in lines if d.id == dish.id), None)

    if quantity > 0:
        if not r.is_open:
            raise closed(r)
        if no := dish_problem(user, [*user.allergens, *cart.extra_allergens], dish):
            raise no
        if lines and cart.restaurant_id != r.id:
            if not replace_cart:
                other = await db.get_one(Restaurant, cart.restaurant_id)
                raise Refusal(
                    "OTHER_RESTAURANT_IN_CART",
                    f"Your cart already has dishes from {other.name}.",
                    "Ask the user before replacing it, then call again with replace_cart true.",
                    current_restaurant_id=other.id,
                )
            await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
            current = None

    target = quantity + (current.quantity if current and mode == "add" else 0)
    if target > settings.max_quantity:
        raise Refusal(
            "QUANTITY_INVALID",
            f"You can order at most {settings.max_quantity} of one dish.",
            already_in_cart=current.quantity if current else 0,
        )
    if target == 0:
        if current:
            await db.delete(current)
    elif current:
        current.quantity = target
    else:
        cart.restaurant_id = r.id
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=target))
    await db.flush()
    out = await _describe(db, user, cart)
    if not out.items:
        cart.restaurant_id = None
    await db.commit()
    return CartResult(cart=out)


async def clear_cart(db: AsyncSession, user: User) -> CartResult:
    cart = await _open_cart(db, user)
    await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id, cart.extra_allergens = None, []
    await db.commit()
    return CartResult(cart=CartOut())


# ---------------------------------------------------------------- preview and place


def second_reasons(user: User, total: int) -> list[str]:
    reasons = []
    if total > settings.high_value_limit:
        reasons.append("HIGH_VALUE")
    if user.default_budget is not None and total > user.default_budget:
        reasons.append("OVER_BUDGET")
    return reasons


def _reason_text(user: User, reasons: list[str]) -> str:
    text = {
        "HIGH_VALUE": f"above {rupees(settings.high_value_limit)}",
        "OVER_BUDGET": f"over the usual budget of {rupees(user.default_budget or 0)}",
    }
    return " and ".join(text[r] for r in reasons)


async def _checked_lines(db: AsyncSession, user: User, cart: Cart) -> tuple[Restaurant, Lines]:
    """Cart lines, after re-running every rule against the current profile and catalogue."""
    lines = await _lines(db, cart.id)
    if not lines:
        raise Refusal("CART_EMPTY", "Your cart is empty.", "Add a dish with add_to_cart first.")
    r = await db.get_one(Restaurant, cart.restaurant_id, populate_existing=True)
    if not r.is_open:
        raise closed(r)
    for _, dish in lines:
        if no := dish_problem(user, [*user.allergens, *cart.extra_allergens], dish):
            raise no
    return r, lines


def _new_confirmation(user: User, cart: Cart, digest: str, total: int, kind: str, reasons):
    return Confirmation(
        id=f"cnf_{secrets.token_urlsafe(18)}",
        user_id=user.id, cart_id=cart.id, cart_hash=digest, total=total,
        address_snapshot=address_of(user), kind=kind, reasons=reasons,
        expires_at=now() + timedelta(seconds=settings.confirmation_ttl_seconds),
    )


async def preview_order(
    db: AsyncSession, user: User, max_total: int | None = None
) -> PreviewResult:
    cart = await _open_cart(db, user)
    r, lines = await _checked_lines(db, user, cart)
    total = sum(d.price * i.quantity for i, d in lines)
    if max_total is not None and total > max_total:
        raise Refusal(
            "BUDGET_EXCEEDED",
            f"The cart comes to {rupees(total)}, which is {rupees(total - max_total)} over the "
            f"{rupees(max_total)} limit.",
            "Change the cart, or ask the user for a new limit.",
            total=total, limit=max_total, over_by=total - max_total,
        )
    reasons = second_reasons(user, total)
    conf = _new_confirmation(
        user, cart, cart_hash(r.id, lines, address_of(user)), total, "first", reasons
    )
    db.add(conf)
    out = await _describe(db, user, cart)
    await db.commit()
    step = (
        "Show this preview to the user and wait for an explicit yes. Only then call place_order "
        "with this confirmation_id. Never confirm on the user's behalf."
    )
    if reasons:
        step += (
            f" The total is {_reason_text(user, reasons)}, so the user will have to say yes twice."
        )
    return PreviewResult(
        confirmation_id=conf.id, expires_at=conf.expires_at,
        expires_in_seconds=settings.confirmation_ttl_seconds, cart=out, total=total,
        eta_min=out.eta_min, delivery_address=user.address,
        budget=BudgetInfo(
            stated_limit=max_total, profile_budget=user.default_budget,
            over_profile_budget="OVER_BUDGET" in reasons,
        ),
        requires_second_confirmation=bool(reasons), second_confirmation_reasons=reasons,
        next_step=step,
    )


async def place_order(db: AsyncSession, user: User, confirmation_id: str) -> OrderResult:
    again = "Call preview_order, show the user the result and get a yes."
    # Locking the confirmation makes simultaneous calls queue here, so exactly one wins.
    conf = await db.scalar(
        select(Confirmation)
        .where(Confirmation.id == confirmation_id.strip(), Confirmation.user_id == user.id)
        .with_for_update()
    )
    if conf is None:
        raise Refusal("CONFIRMATION_INVALID", "That confirmation isn't valid.", again)
    if conf.used_at is not None:
        raise Refusal("CONFIRMATION_USED", "That confirmation was already used.", again)
    if conf.expires_at <= now():
        raise Refusal("CONFIRMATION_EXPIRED", "That confirmation has expired.", again)

    changed = Refusal("CART_CHANGED", "Your cart or address changed after the preview.", again)
    cart = await db.scalar(select(Cart).where(Cart.id == conf.cart_id).with_for_update())
    if cart is None or cart.status != "open":
        raise changed
    try:
        r, lines = await _checked_lines(db, user, cart)
    except Refusal as no:
        raise changed if no.code == "CART_EMPTY" else no from None
    if cart_hash(r.id, lines, address_of(user)) != conf.cart_hash:
        raise changed

    total = sum(d.price * i.quantity for i, d in lines)
    used = await db.execute(
        update(Confirmation)
        .where(
            Confirmation.id == conf.id,
            Confirmation.used_at.is_(None),
            Confirmation.expires_at > now(),
        )
        .values(used_at=now())
    )
    if used.rowcount != 1:
        raise Refusal("CONFIRMATION_USED", "That confirmation was already used.", again)

    reasons = second_reasons(user, total)
    if reasons and conf.kind == "first":
        second = _new_confirmation(user, cart, conf.cart_hash, total, "second", reasons)
        db.add(second)
        await db.commit()
        raise Refusal(
            "SECOND_CONFIRMATION_REQUIRED",
            f"Not placed yet: the total is {rupees(total)}, {_reason_text(user, reasons)}.",
            "Ask the user again. Only after a second yes, call place_order with the new "
            "confirmation_id in details.",
            confirmation_id=second.id, total=total, reasons=reasons,
            expires_in_seconds=settings.confirmation_ttl_seconds,
        )

    prep, travel = max(d.prep_minutes for _, d in lines), travel_for(user, r)[1]
    placed = now()
    preparing = placed + timedelta(seconds=settings.sim_prepare_seconds)
    out_at = preparing + timedelta(minutes=prep / settings.sim_speed)
    order = Order(
        id=f"ord_{secrets.token_hex(6)}", user_id=user.id, restaurant_id=r.id,
        confirmation_id=conf.id, total=total, eta_min=prep + travel,
        address_snapshot=conf.address_snapshot, placed_at=placed,
        accepted_at=placed + timedelta(seconds=settings.sim_accept_seconds),
        preparing_at=preparing, out_at=out_at,
        delivered_at=out_at + timedelta(minutes=travel / settings.sim_speed),
    )
    db.add(order)
    await db.flush()
    db.add_all(
        OrderItem(
            order_id=order.id, dish_id=d.id, name=d.name, unit_price=d.price, quantity=i.quantity
        )
        for i, d in lines
    )
    cart.status = "ordered"
    await db.commit()
    return await _describe_order(db, order)


# ---------------------------------------------------------------- after placing

STAGES = (
    ("PLACED", "placed_at"),
    ("ACCEPTED", "accepted_at"),
    ("PREPARING", "preparing_at"),
    ("OUT_FOR_DELIVERY", "out_at"),
    ("DELIVERED", "delivered_at"),
)


def timeline(order: Order, at: datetime) -> list[StatusAt]:
    """The simulator: status is worked out from the stored schedule, so it can't get stuck."""
    end = min(at, order.cancelled_at) if order.cancelled_at else at
    steps = [
        StatusAt(status=s, at=getattr(order, f)) for s, f in STAGES if getattr(order, f) <= end
    ]
    if order.cancelled_at:
        steps.append(StatusAt(status="CANCELLED", at=order.cancelled_at))
    return steps


async def _describe_order(db: AsyncSession, order: Order) -> OrderResult:
    at = now()
    steps = timeline(order, at)
    status = steps[-1].status
    if status in ("DELIVERED", "CANCELLED"):
        remaining = 0
    else:
        left = (order.delivered_at - at).total_seconds() / 60 * settings.sim_speed
        remaining = max(1, min(order.eta_min, math.ceil(left)))
    items = await db.scalars(select(OrderItem).where(OrderItem.order_id == order.id))
    r = await db.get_one(Restaurant, order.restaurant_id)
    return OrderResult(
        order_id=order.id, status=status, restaurant_name=r.name,
        items=[
            OrderLine(dish_id=i.dish_id, name=i.name, quantity=i.quantity, unit_price=i.unit_price)
            for i in items
        ],
        total=order.total, eta_min=order.eta_min, eta_remaining_min=remaining,
        delivery_address=order.address_snapshot["text"], placed_at=order.placed_at,
        cancelled_at=order.cancelled_at, can_cancel=status in ("PLACED", "ACCEPTED"),
        timeline=steps,
    )


async def _own_order(db: AsyncSession, user: User, order_id: str | None, lock=False) -> Order:
    query = select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(1)
    if order_id:
        query = query.where(Order.id == order_id.strip())
    order = await db.scalar(query.with_for_update() if lock else query)
    if order is None:
        raise Refusal(
            "NOT_FOUND", "That order wasn't found." if order_id else "You have no orders yet."
        )
    return order


async def track_order(db: AsyncSession, user: User, order_id: str | None = None) -> OrderResult:
    return await _describe_order(db, await _own_order(db, user, order_id))


async def cancel_order(
    db: AsyncSession, user: User, order_id: str, reason: str | None = None
) -> OrderResult:
    order = await _own_order(db, user, order_id, lock=True)
    status = timeline(order, now())[-1].status
    if status == "CANCELLED":
        raise Refusal("ALREADY_CANCELLED", "That order is already cancelled.")
    if status not in ("PLACED", "ACCEPTED"):
        raise Refusal(
            "TOO_LATE_TO_CANCEL",
            "The kitchen has started on this order, so it can no longer be cancelled.",
            status=status,
        )
    order.cancelled_at, order.cancel_reason = now(), (reason or "")[:300] or None
    await db.commit()
    return await _describe_order(db, order)


async def list_orders(db: AsyncSession, user: User, limit: int = 20) -> list[OrderResult]:
    orders = await db.scalars(
        select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(limit)
    )
    return [await _describe_order(db, o) for o in orders.all()]


