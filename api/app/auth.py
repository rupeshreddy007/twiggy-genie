import hashlib
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .db import get_session
from .models import AccessToken, User
from .ordering import now

_hasher = PasswordHasher()
_DUMMY = _hasher.hash("not a real password")
TTL = {"web": timedelta(days=14), "eval": None, "mcp": None}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def password_ok(stored: str | None, password: str) -> bool:
    """Takes the same time whether or not the account exists."""
    try:
        return _hasher.verify(stored or _DUMMY, password) and stored is not None
    except (Argon2Error, InvalidHashError):
        return False


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(db: AsyncSession, user: User, kind: str, ttl: timedelta | None = None) -> str:
    """Adds the token to the session. The caller commits. Only the hash is stored."""
    token = f"twg_{secrets.token_urlsafe(32)}"
    ttl = ttl or TTL[kind]
    db.add(
        AccessToken(
            token_hash=_digest(token), user_id=user.id, kind=kind,
            expires_at=now() + ttl if ttl else None,
        )
    )
    return token


def bearer(header: str | None) -> str | None:
    scheme, _, token = (header or "").partition(" ")
    return token.strip() or None if scheme.lower() == "bearer" else None


async def find_token(db: AsyncSession, token: str | None) -> tuple[User, AccessToken] | None:
    if not token:
        return None
    row = (
        await db.execute(
            select(User, AccessToken)
            .join(AccessToken, AccessToken.user_id == User.id)
            .where(AccessToken.token_hash == _digest(token), AccessToken.revoked_at.is_(None))
        )
    ).first()
    if row is None or (row[1].expires_at and row[1].expires_at <= now()):
        return None
    return row[0], row[1]


async def current(request: Request, db: AsyncSession = Depends(get_session)):
    found = await find_token(db, bearer(request.headers.get("authorization")))
    if found is None:
        raise HTTPException(401, "Log in first.", {"WWW-Authenticate": "Bearer"})
    return found


async def current_user(found=Depends(current)) -> User:
    return found[0]


class RateLimit:
    """Sliding one-minute window per client. Enough for a single API process."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.seen: dict[str, deque[float]] = defaultdict(deque)

    def __call__(self, request: Request) -> None:
        # The host's proxy appends the address it saw, so the last entry is the trustworthy one.
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        key = forwarded or (request.client.host if request.client else "unknown")
        # Everyone on the web app arrives through its server, so it passes on who is asking.
        vouched = request.headers.get("x-twiggy-proxy", "").encode()
        if settings.proxy_secret and secrets.compare_digest(
            vouched, settings.proxy_secret.encode()
        ):
            key = request.headers.get("x-client-ip") or key
        window, at = self.seen[key], time.monotonic()
        while window and at - window[0] > 60:
            window.popleft()
        if len(window) >= self.per_minute:
            raise HTTPException(429, "Too many requests. Try again in a minute.")
        window.append(at)
        if len(self.seen) > 10_000:
            self.seen.clear()
