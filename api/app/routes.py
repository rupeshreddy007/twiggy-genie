import asyncio
import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from . import catalogue, ordering, rules
from .auth import (
    RateLimit,
    current,
    current_user,
    hash_password,
    issue_token,
    password_ok,
)
from .config import settings
from .db import Session, get_session
from .models import AccessToken, City, User
from .schemas import CartResult, MenuResult, OrderResult, PreviewResult, SearchResult

router = APIRouter(prefix="/api")
DB = Annotated[AsyncSession, Depends(get_session)]
Me = Annotated[User, Depends(current_user)]


async def web_only(found=Depends(current)) -> User:
    """Food rules and tokens belong to the person, so assistants' tokens can't change them."""
    if found[1].kind != "web":
        raise HTTPException(403, "Only the signed-in web app can do this.")
    return found[0]


Person = Annotated[User, Depends(web_only)]
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    ),
]
eval_limit = RateLimit(settings.eval_tokens_per_minute)
login_limit = RateLimit(20)


@router.get("/health")
async def health(db: DB):
    await db.execute(text("select 1"))
    return {"ok": True}


# ---------------------------------------------------------------- accounts


class ProfileIn(BaseModel):
    address: str | None = Field(None, max_length=200)
    city: str | None = None
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    diet: str | None = None
    allergens: list[str] | None = Field(None, max_length=30)
    budget: int | None = Field(None, ge=1, le=100_000)
    language: str | None = Field(None, pattern="^(en|hinglish)$")


class SignUp(ProfileIn):
    email: Email
    password: str = Field(min_length=8, max_length=128)
    city: str
    diet: str


class LogIn(BaseModel):
    email: Email
    password: str = Field(max_length=128)


class EvalProfile(BaseModel):
    diet: str
    allergens: list[str] = Field(default_factory=list, max_length=30)
    city: str
    budget: int | None = Field(None, ge=0)


class ProfileOut(BaseModel):
    email: str | None
    address: str
    city: str
    diet: str
    allergens: list[str]
    budget: int | None
    language: str


def profile_out(u: User) -> ProfileOut:
    return ProfileOut(
        email=u.email, address=u.address, city=u.city, diet=u.diet, allergens=u.allergens,
        budget=u.default_budget, language=u.language,
    )


def _diet(value: str) -> str:
    if (diet := rules.normalise_diet(value)) is None:
        raise HTTPException(400, "diet must be veg, jain, eggetarian or nonveg.")
    return diet


async def _city(db: AsyncSession, value: str) -> City:
    name = rules.normalise_city(value)
    if name is None:
        raise HTTPException(400, f"city must be one of: {', '.join(rules.CITIES)}.")
    return await db.get_one(City, name)


async def _apply(db: AsyncSession, user: User, body: ProfileIn) -> None:
    given = body.model_fields_set
    if body.diet is not None:
        user.diet = _diet(body.diet)
    if body.allergens is not None:
        user.allergens = rules.normalise_allergens(body.allergens)
        user.allergens_raw = body.allergens
    if body.city is not None:
        city = await _city(db, body.city)
        if city.name != user.city:
            user.city, user.lat, user.lng = city.name, city.lat, city.lng
    if body.lat is not None and body.lng is not None:
        centre = await db.get_one(City, user.city)
        if rules.distance_km(body.lat, body.lng, centre.lat, centre.lng) > 60:
            raise HTTPException(400, f"That location is not in {user.city}.")
        user.lat, user.lng = body.lat, body.lng
    if body.address is not None:
        user.address = body.address.strip()
    if not user.address:
        user.address = f"City centre, {user.city}"
    if "budget" in given:
        user.default_budget = body.budget
    if body.language is not None:
        user.language = body.language


def _new_user(**fields) -> User:
    return User(
        id=uuid.uuid4(),
        **{"address": "", "city": "", "allergens": [], "allergens_raw": [], "default_budget": None,
           "language": "en", "is_eval": False, **fields},
    )


@router.post("/eval/token", dependencies=[Depends(eval_limit)])
async def eval_token(body: EvalProfile, db: DB):
    """Contract endpoint: a fresh user with this profile, and a bearer token for /mcp."""
    user = _new_user(is_eval=True)
    await _apply(db, user, ProfileIn(diet=body.diet, allergens=body.allergens, city=body.city))
    user.default_budget = body.budget or None
    db.add(user)
    await db.flush()
    token = issue_token(db, user, "eval", timedelta(hours=settings.eval_token_ttl_hours))
    await db.commit()
    return {"token": token}


@router.post("/auth/signup", status_code=201, dependencies=[Depends(login_limit)])
async def signup(body: SignUp, db: DB):
    user = _new_user(email=body.email, password_hash=hash_password(body.password))
    await _apply(db, user, body)
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(409, "An account with that email already exists.") from None
    token = issue_token(db, user, "web")
    await db.commit()
    return {"token": token, "profile": profile_out(user)}


@router.post("/auth/login", dependencies=[Depends(login_limit)])
async def login(body: LogIn, db: DB):
    user = await db.scalar(select(User).where(User.email == body.email))
    if not password_ok(user.password_hash if user else None, body.password):
        raise HTTPException(401, "Email or password is wrong.")
    token = issue_token(db, user, "web")
    await db.commit()
    return {"token": token, "profile": profile_out(user)}


@router.post("/auth/logout", status_code=204)
async def logout(db: DB, found=Depends(current)):
    found[1].revoked_at = ordering.now()
    await db.commit()


@router.get("/profile")
async def get_profile(user: Me) -> ProfileOut:
    return profile_out(user)


@router.patch("/profile")
async def patch_profile(body: ProfileIn, user: Person, db: DB) -> ProfileOut:
    await _apply(db, user, body)
    await db.commit()
    return profile_out(user)


class TokenOut(BaseModel):
    id: uuid.UUID
    created_at: datetime


@router.get("/tokens")
async def list_tokens(user: Person, db: DB) -> list[TokenOut]:
    rows = await db.scalars(
        select(AccessToken)
        .where(
            AccessToken.user_id == user.id, AccessToken.kind == "mcp",
            AccessToken.revoked_at.is_(None),
        )
        .order_by(AccessToken.created_at.desc())
    )
    return [TokenOut(id=t.id, created_at=t.created_at) for t in rows]


@router.post("/tokens", status_code=201)
async def create_token(user: Person, db: DB):
    token = issue_token(db, user, "mcp")
    await db.commit()
    return {"token": token}


@router.delete("/tokens/{token_id}", status_code=204)
async def revoke_token(token_id: uuid.UUID, user: Person, db: DB):
    done = await db.execute(
        update(AccessToken)
        .where(
            AccessToken.id == token_id, AccessToken.user_id == user.id, AccessToken.kind == "mcp"
        )
        .values(revoked_at=ordering.now())
    )
    if not done.rowcount:
        raise HTTPException(404, "No such token.")
    await db.commit()


# ---------------------------------------------------------------- commerce


@router.get("/search")
async def search(
    user: Me,
    db: DB,
    q: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_min: int | None = None,
    include_closed: bool = False,
    limit: int = 10,
) -> SearchResult:
    return await catalogue.search(
        db, user, query=q, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
        min_rating=min_rating, max_eta_min=max_eta_min, include_closed=include_closed, limit=limit,
    )


@router.get("/restaurants/{restaurant_id}/menu")
async def menu(restaurant_id: str, user: Me, db: DB) -> MenuResult:
    return await catalogue.menu(db, user, restaurant_id)


class CartChange(BaseModel):
    dish_id: str
    quantity: int = 1
    mode: str = "add"
    replace_cart: bool = False


class PreviewIn(BaseModel):
    max_total: int | None = None


class PlaceIn(BaseModel):
    confirmation_id: str


@router.get("/cart")
async def cart(user: Me, db: DB) -> CartResult:
    return await ordering.view_cart(db, user)


@router.post("/cart/items")
async def change_cart(body: CartChange, user: Me, db: DB) -> CartResult:
    return await ordering.add_to_cart(
        db, user, body.dish_id, body.quantity, body.mode, body.replace_cart
    )


@router.delete("/cart")
async def empty_cart(user: Me, db: DB) -> CartResult:
    return await ordering.clear_cart(db, user)


@router.post("/orders/preview")
async def preview(body: PreviewIn, user: Me, db: DB) -> PreviewResult:
    return await ordering.preview_order(db, user, body.max_total)


@router.post("/orders", status_code=201)
async def place(body: PlaceIn, user: Me, db: DB) -> OrderResult:
    return await ordering.place_order(db, user, body.confirmation_id)


@router.get("/orders")
async def orders(user: Me, db: DB) -> list[OrderResult]:
    return await ordering.list_orders(db, user)


@router.get("/orders/{order_id}")
async def order(order_id: str, user: Me, db: DB) -> OrderResult:
    return await ordering.track_order(db, user, order_id)


@router.post("/orders/{order_id}/cancel")
async def cancel(order_id: str, user: Me, db: DB) -> OrderResult:
    return await ordering.cancel_order(db, user, order_id)


@router.get("/orders/{order_id}/events")
async def order_events(order_id: str, user: Me, request: Request) -> StreamingResponse:
    """Live tracking (G3): one event whenever the status or the minutes left change."""
    async with Session() as db:
        first = await ordering.track_order(db, user, order_id)  # 404 before the stream opens

    async def stream():
        result, last = first, None
        while True:
            seen = (result.status, result.eta_remaining_min)
            if seen != last:
                yield f"event: order_status\ndata: {result.model_dump_json()}\n\n"
                last = seen
            if result.status in ("DELIVERED", "CANCELLED") or await request.is_disconnected():
                return
            await asyncio.sleep(1)
            async with Session() as db:
                result = await ordering.track_order(db, user, order_id)

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
