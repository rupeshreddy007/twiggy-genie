"""Accounts: email sign-up with a code, Google sign-in, password reset, closing an account.

An account row exists only once someone has proved they own the email. Until then the details wait
in `auth_codes`, tied to the one browser that sent them. So nobody can claim another person's
email first, and replies never reveal whether an email has an account.
"""

import asyncio
import base64
import hashlib
import json
import logging
import secrets
import time
import uuid
from datetime import timedelta
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from . import mail
from .auth import (
    RateLimit,
    current,
    hash_password,
    issue_token,
    password_ok,
)
from .config import settings
from .models import AccessToken, AuthCode, LoginFailure, User
from .ordering import now
from .routes import DB, Person, ProfileIn, _apply, _new_user, profile_out

log = logging.getLogger("twiggy.accounts")
router = APIRouter(prefix="/api/auth")
limit = Depends(RateLimit(20))

CODE_TTL = timedelta(minutes=15)
CODE_TRIES = 5
CODES_PER_HOUR = 5
LOGIN_FAILURES = 10
LOGIN_WINDOW = timedelta(minutes=15)
COMMON = {
    "password", "password1", "password12", "password123", "passw0rd123", "1234567890",
    "12345678910", "0123456789", "123456789a", "qwertyuiop", "qwerty12345", "1q2w3e4r5t",
    "iloveyou123", "welcome123", "admin12345", "india12345", "abcd123456", "letmein123",
}


def _strong(password: str) -> str:
    if password.lower() in COMMON or len(set(password)) < 4:
        raise ValueError("That password is too easy to guess. Try a few words together.")
    return password


Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    ),
]
NewPassword = Annotated[str, Field(min_length=10, max_length=128), AfterValidator(_strong)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{6}$")]


class Rules(ProfileIn):
    city: str
    diet: str


class SignUp(Rules):
    email: Email
    password: NewPassword


class LogIn(BaseModel):
    email: Email
    password: str = Field(max_length=128)


class Verify(BaseModel):
    challenge: uuid.UUID
    code: Code


class Forgot(BaseModel):
    email: Email


class Reset(Verify):
    password: NewPassword


class GoogleCode(BaseModel):
    code: str = Field(max_length=2000)
    verifier: str = Field(max_length=200)
    nonce: str = Field(max_length=200)
    redirect_uri: str = Field(max_length=500)


class GoogleFinish(Rules):
    challenge: uuid.UUID


class ChangePassword(BaseModel):
    current: str = Field(max_length=128)
    password: NewPassword


class CloseAccount(BaseModel):
    confirm: str = Field(max_length=254, description="The password, or the email if there is none")


# ---------------------------------------------------------------- helpers


def _code_hash(challenge: uuid.UUID, code: str) -> str:
    return hashlib.sha256(f"{challenge}:{code}".encode()).hexdigest()


async def _hash(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def _start(db, email: str, purpose: str, payload: dict[str, Any]) -> tuple[uuid.UUID, str]:
    """Saves a challenge and returns it with its code. The caller commits."""
    # One at a time per email, so parallel requests can't pass the limit.
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(email))))
    await db.execute(delete(AuthCode).where(AuthCode.created_at < now() - timedelta(days=1)))
    recent = await db.scalar(
        select(func.count()).where(
            AuthCode.email == email, AuthCode.purpose == purpose,
            AuthCode.created_at > now() - timedelta(hours=1),
        )
    )
    if recent >= CODES_PER_HOUR:
        raise HTTPException(429, "Too many codes for this email. Try again in an hour.")
    challenge, code = uuid.uuid4(), f"{secrets.randbelow(1_000_000):06d}"
    db.add(
        AuthCode(
            id=challenge, email=email, purpose=purpose, payload=payload,
            code_hash=_code_hash(challenge, code), expires_at=now() + CODE_TTL,
        )
    )
    return challenge, code


async def _finish(db, challenge: uuid.UUID, purpose: str, code: str | None) -> AuthCode:
    """Uses up a challenge. `code` is None only for Google, which has already proved the email."""
    row = await db.scalar(select(AuthCode).where(AuthCode.id == challenge).with_for_update())
    wrong = HTTPException(400, "That code is wrong or has expired.")
    if (
        row is None or row.purpose != purpose or row.used_at or row.expires_at <= now()
        or row.attempts >= CODE_TRIES
    ):
        raise wrong
    if code is not None and not secrets.compare_digest(row.code_hash, _code_hash(row.id, code)):
        row.attempts += 1
        await db.commit()
        raise wrong
    row.used_at = now()
    return row


async def _revoke(db, user: User, *kinds: str, keep: uuid.UUID | None = None) -> None:
    query = update(AccessToken).where(
        AccessToken.user_id == user.id, AccessToken.kind.in_(kinds),
        AccessToken.revoked_at.is_(None),
    )
    if keep:
        query = query.where(AccessToken.id != keep)
    await db.execute(query.values(revoked_at=now()))


async def _create(db, payload: dict[str, Any], **identity) -> User:
    user = _new_user(**identity)
    await _apply(db, user, ProfileIn(**payload))
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(409, "That account already exists. Please log in.") from None
    return user


async def _signed_in(db, user: User) -> dict:
    token = issue_token(db, user, "web")
    await db.commit()
    return {"token": token, "profile": profile_out(user)}


CHANGED = [
    "The password for your Twiggy account was just changed.",
    "If this wasn't you, choose 'Forgot password' on the login page now.",
]
EXPIRES = "It works for 15 minutes. If you didn't ask for this, you can ignore this email."

# ---------------------------------------------------------------- email and password


@router.get("/options")
async def options():
    return {"google_client_id": settings.google_client_id if settings.google_client_secret else ""}


@router.post("/signup", status_code=202, dependencies=[limit])
async def signup(body: SignUp, db: DB, later: BackgroundTasks):
    mail.require_mail()
    rules = body.model_dump(exclude={"email", "password"}, exclude_unset=True)
    await _apply(db, _new_user(), ProfileIn(**rules))  # reject bad rules before emailing anyone
    password_hash = await _hash(body.password)
    challenge, code = await _start(
        db, body.email, "signup", {"password_hash": password_hash, "rules": rules}
    )
    taken = await db.scalar(select(User.id).where(User.email == body.email))
    await db.commit()
    if taken:  # same reply either way; only the inbox owner learns the difference
        later.add_task(
            mail.send, body.email, "You already have a Twiggy account",
            ["Someone tried to sign up with this email, but it already has an account.",
             "If it was you, log in or choose 'Forgot password'. If not, ignore this email."],
        )
    else:
        later.add_task(
            mail.send, body.email, f"{code} is your Twiggy code",
            ["Use this code to finish creating your account:", EXPIRES], code,
        )
    return {"challenge": challenge}


@router.post("/verify", status_code=201, dependencies=[limit])
async def verify(body: Verify, db: DB):
    row = await _finish(db, body.challenge, "signup", body.code)
    user = await _create(
        db, row.payload["rules"], email=row.email, password_hash=row.payload["password_hash"]
    )
    row.payload = {}
    return await _signed_in(db, user)


@router.post("/login", dependencies=[limit])
async def login(body: LogIn, db: DB):
    since = now() - LOGIN_WINDOW
    failures = await db.scalar(
        select(func.count()).where(
            LoginFailure.email == body.email, LoginFailure.created_at > since
        )
    )
    if failures >= LOGIN_FAILURES:
        raise HTTPException(429, "Too many tries. Wait 15 minutes, or reset your password.")
    user = await db.scalar(select(User).where(User.email == body.email))
    stored = user.password_hash if user else None
    if not await asyncio.to_thread(password_ok, stored, body.password):
        await db.execute(delete(LoginFailure).where(LoginFailure.created_at <= since))
        db.add(LoginFailure(email=body.email))
        await db.commit()
        raise HTTPException(401, "Email or password is wrong.")
    await db.execute(delete(LoginFailure).where(LoginFailure.email == body.email))
    return await _signed_in(db, user)


@router.post("/forgot", status_code=202, dependencies=[limit])
async def forgot(body: Forgot, db: DB, later: BackgroundTasks):
    mail.require_mail()
    challenge, code = await _start(db, body.email, "reset", {})
    known = await db.scalar(select(User.id).where(User.email == body.email))
    await db.commit()
    if known:
        later.add_task(
            mail.send, body.email, f"{code} is your Twiggy reset code",
            ["Use this code to choose a new password:", EXPIRES], code,
        )
    return {"challenge": challenge}


@router.post("/reset", dependencies=[limit])
async def reset(body: Reset, db: DB, later: BackgroundTasks):
    new_hash = await _hash(body.password)
    row = await _finish(db, body.challenge, "reset", body.code)
    user = await db.scalar(select(User).where(User.email == row.email))
    if user is None:
        raise HTTPException(400, "That code is wrong or has expired.")
    user.password_hash = new_hash
    # Whoever had access before loses it, other apps included.
    await _revoke(db, user, "web", "mcp")
    await db.execute(delete(LoginFailure).where(LoginFailure.email == row.email))
    later.add_task(mail.send, row.email, "Your Twiggy password was changed", CHANGED)
    return await _signed_in(db, user)


# ---------------------------------------------------------------- Google


async def _google_claims(body: GoogleCode) -> dict:
    """Swaps the one-time code for the person's identity.

    The ID token comes straight from Google over TLS in exchange for our secret, so OpenID Connect
    (Core 3.1.3.7) lets TLS stand in for checking its signature. Everything else is checked.
    """
    failed = HTTPException(400, "Google sign-in didn't work. Please try again.")
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            reply = await http.post(
                settings.google_token_url,
                data={
                    "code": body.code, "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                    "redirect_uri": body.redirect_uri, "code_verifier": body.verifier,
                    "grant_type": "authorization_code",
                },
            )
        if reply.is_error:
            log.warning("google refused the code: %s %s", reply.status_code, reply.text[:200])
            raise failed
        part = reply.json()["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        log.warning("google sign-in failed: %s", type(e).__name__)
        raise failed from None
    if (
        claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com")
        or claims.get("aud") != settings.google_client_id
        or claims.get("exp", 0) < time.time()
        or not secrets.compare_digest(str(claims.get("nonce", "")), body.nonce)
        or claims.get("email_verified") is not True
        or not claims.get("sub") or not claims.get("email")
    ):
        log.warning("google sign-in: a claim did not match")
        raise failed
    return claims


@router.post("/google", dependencies=[limit])
async def google(body: GoogleCode, db: DB):
    """Logs in, or returns a challenge for a new person to finish with their food rules."""
    if not (settings.google_client_id and settings.google_client_secret):
        raise HTTPException(503, "Google sign-in isn't set up on this server yet.")
    claims = await _google_claims(body)
    sub, email = claims["sub"], claims["email"].lower()
    found = (
        await db.scalars(select(User).where(or_(User.google_sub == sub, User.email == email)))
    ).all()
    user = next((u for u in found if u.google_sub == sub), None)
    if user is None and found:
        # Google speaks for Gmail and Workspace addresses. For others it only checked once, and
        # the address may have changed hands, so the password has to settle it.
        if found[0].google_sub or not (email.endswith("@gmail.com") or claims.get("hd")):
            raise HTTPException(409, "This email has an account. Log in with your password.")
        user = found[0]
        user.google_sub = sub
    if user:
        return await _signed_in(db, user)
    challenge, _ = await _start(db, email, "google", {"sub": sub})
    await db.commit()
    return {"challenge": challenge}


@router.post("/google/finish", status_code=201, dependencies=[limit])
async def google_finish(body: GoogleFinish, db: DB):
    row = await _finish(db, body.challenge, "google", None)
    rules = body.model_dump(exclude={"challenge"}, exclude_unset=True)
    user = await _create(db, rules, email=row.email, google_sub=row.payload["sub"])
    return await _signed_in(db, user)


# ---------------------------------------------------------------- signed in


@router.post("/logout", status_code=204)
async def logout(db: DB, found=Depends(current)):
    found[1].revoked_at = now()
    await db.commit()


@router.post("/logout-everywhere", status_code=204)
async def logout_everywhere(user: Person, db: DB):
    await _revoke(db, user, "web")
    await db.commit()


async def _check_password(db, user: User, password: str) -> None:
    """Shares login's limit, so a stolen session can't be used to guess the password."""
    failures = await db.scalar(
        select(func.count()).where(
            LoginFailure.email == user.email, LoginFailure.created_at > now() - LOGIN_WINDOW
        )
    )
    if failures >= LOGIN_FAILURES:
        raise HTTPException(429, "Too many tries. Wait 15 minutes.")
    if not await asyncio.to_thread(password_ok, user.password_hash, password):
        db.add(LoginFailure(email=user.email))
        await db.commit()
        raise HTTPException(400, "Your current password is wrong.")


@router.post("/password", status_code=204, dependencies=[limit])
async def change_password(
    body: ChangePassword, user: Person, db: DB, later: BackgroundTasks, found=Depends(current)
):
    if user.password_hash is None:
        raise HTTPException(409, "You sign in with Google. Use 'Forgot password' to add one.")
    await _check_password(db, user, body.current)
    user.password_hash = await _hash(body.password)
    await _revoke(db, user, "web", keep=found[1].id)
    await db.commit()
    later.add_task(mail.send, user.email, "Your Twiggy password was changed", CHANGED)


@router.post("/close", status_code=204, dependencies=[limit])
async def close_account(body: CloseAccount, user: Person, db: DB):
    """Deletes the person and everything of theirs: cart, orders, chats and tokens."""
    if user.password_hash:
        await _check_password(db, user, body.confirm)
    elif body.confirm.strip().lower() != user.email:
        raise HTTPException(400, "Type your email exactly to confirm.")
    await db.execute(delete(AuthCode).where(AuthCode.email == user.email))
    await db.execute(delete(LoginFailure).where(LoginFailure.email == user.email))
    await db.execute(delete(User).where(User.id == user.id))
    await db.commit()
