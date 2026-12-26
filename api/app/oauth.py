"""OAuth 2.1 for MCP clients that can't hold a pasted token, such as ChatGPT.

The app registers itself, sends the person to Twiggy to say yes, and gets a short-lived access
token plus a refresh token. An access token is an ordinary Twiggy bearer token of kind "oauth",
so /mcp treats it like any other: the same food rules and confirmation ids apply.
"""

import base64
import hashlib
import secrets
import uuid
from datetime import timedelta
from typing import Annotated
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .auth import RateLimit, issue_token
from .config import settings
from .db import get_session
from .models import AccessToken, OAuthClient, OAuthGrant, OAuthRequest, User
from .ordering import now
from .routes import Person

router = APIRouter()
DB = Annotated[AsyncSession, Depends(get_session)]
ACCESS_TTL = timedelta(hours=1)
ASK_TTL = timedelta(minutes=10)
SCOPE = "order"
limit = Depends(RateLimit(30))


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def base_url(request: Request) -> str:
    if settings.public_url:
        return settings.public_url.rstrip("/")
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    return f"{proto}://{request.headers.get('host', request.url.netloc)}"


def _redirect_ok(uri: str) -> bool:
    """HTTPS, or plain HTTP only to this machine (desktop apps listen there)."""
    u = urlsplit(uri)
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    return bool(u.hostname) and not u.fragment and (u.scheme == "https" or (u.scheme == "http" and local))


# ---------------------------------------------------------------- discovery


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
async def resource(request: Request):
    base = base_url(request)
    return {
        "resource": f"{base}/mcp", "authorization_servers": [base],
        "bearer_methods_supported": ["header"], "scopes_supported": [SCOPE],
        "resource_name": "Twiggy food ordering",
    }


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/oauth-authorization-server/mcp")
async def server(request: Request):
    base = base_url(request)
    return {
        "issuer": base, "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token", "registration_endpoint": f"{base}/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"], "scopes_supported": [SCOPE],
    }


# ---------------------------------------------------------------- the app's side


class Registration(BaseModel):
    redirect_uris: list[str] = Field(min_length=1, max_length=10)
    client_name: str = Field("An app", max_length=80)


@router.post("/oauth/register", status_code=201, dependencies=[limit])
async def register(body: Registration, db: DB):
    if not all(len(u) <= 500 and _redirect_ok(u) for u in body.redirect_uris):
        return JSONResponse({"error": "invalid_redirect_uri",
                             "error_description": "Redirect URIs must use https."}, 400)
    name = " ".join(body.client_name.split()) or "An app"
    client = OAuthClient(id=f"app_{secrets.token_urlsafe(12)}", name=name,
                         redirect_uris=body.redirect_uris)
    db.add(client)
    await db.commit()
    return {
        "client_id": client.id, "client_name": name, "redirect_uris": client.redirect_uris,
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }


@router.get("/oauth/authorize", dependencies=[limit])
async def authorize(
    db: DB, client_id: str = "", redirect_uri: str = "", response_type: str = "",
    code_challenge: str = "", code_challenge_method: str = "", state: str | None = None,
):
    """Checks the app's request, then hands the person to the web app to log in and decide."""
    client = await db.get(OAuthClient, client_id)
    if client is None or redirect_uri not in client.redirect_uris:
        # Never redirect to an address we can't vouch for.
        raise HTTPException(400, "This app isn't registered with Twiggy, or its address changed.")
    if response_type != "code" or code_challenge_method != "S256" or not 43 <= len(code_challenge) <= 128:
        sep = "&" if "?" in redirect_uri else "?"
        problem = {"error": "invalid_request", **({"state": state} if state else {})}
        return RedirectResponse(f"{redirect_uri}{sep}{urlencode(problem)}", 302)
    ask = OAuthRequest(
        id=secrets.token_urlsafe(24), client_id=client.id, redirect_uri=redirect_uri,
        challenge=code_challenge, state=state, expires_at=now() + ASK_TTL,
    )
    db.add(ask)
    await db.commit()
    return RedirectResponse(f"{settings.web_url.rstrip('/')}/connect?request={ask.id}", 302)


def _oauth_error(code: str, text: str) -> JSONResponse:
    return JSONResponse({"error": code, "error_description": text}, 400,
                        {"Cache-Control": "no-store"})


def _tokens(db: AsyncSession, user: User, grant: OAuthGrant) -> dict:
    """A fresh access token and a new refresh token; the old refresh token stops working."""
    refresh = f"twr_{secrets.token_urlsafe(32)}"
    grant.refresh_hash = _hash(refresh)
    access = issue_token(db, user, "oauth", ACCESS_TTL)
    return {"access_token": access, "token_type": "Bearer",
            "expires_in": int(ACCESS_TTL.total_seconds()), "refresh_token": refresh, "scope": SCOPE}


@router.post("/oauth/token", dependencies=[limit])
async def token(
    db: DB, grant_type: Annotated[str, Form()] = "", code: Annotated[str, Form()] = "",
    redirect_uri: Annotated[str, Form()] = "", client_id: Annotated[str, Form()] = "",
    code_verifier: Annotated[str, Form()] = "", refresh_token: Annotated[str, Form()] = "",
):
    if grant_type == "authorization_code":
        ask = await db.scalar(
            select(OAuthRequest).where(OAuthRequest.code_hash == _hash(code)).with_for_update()
        )
        proof = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest())
        if (
            ask is None or ask.used_at or ask.expires_at <= now() or ask.user_id is None
            or ask.client_id != client_id or ask.redirect_uri != redirect_uri
            or not secrets.compare_digest(proof.rstrip(b"=").decode(), ask.challenge)
        ):
            return _oauth_error("invalid_grant", "That code is wrong, used or expired.")
        ask.used_at = now()
        user = await db.get_one(User, ask.user_id)
        grant = OAuthGrant(id=uuid.uuid4(), user_id=user.id, client_id=ask.client_id, refresh_hash="")
        db.add(grant)
    elif grant_type == "refresh_token":
        grant = await db.scalar(
            select(OAuthGrant)
            .where(OAuthGrant.refresh_hash == _hash(refresh_token), OAuthGrant.revoked_at.is_(None))
            .with_for_update()
        )
        if grant is None or (client_id and grant.client_id != client_id):
            return _oauth_error("invalid_grant", "That refresh token is wrong or was disconnected.")
        user = await db.get_one(User, grant.user_id)
    else:
        return _oauth_error("unsupported_grant_type", "Use authorization_code or refresh_token.")
    body = _tokens(db, user, grant)
    await db.flush()
    await db.execute(
        update(AccessToken).where(AccessToken.token_hash == _hash(body["access_token"]))
        .values(grant_id=grant.id)
    )
    await db.commit()
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- the person's side


async def _asked(db: AsyncSession, request_id: str) -> tuple[OAuthRequest, OAuthClient]:
    ask = await db.scalar(select(OAuthRequest).where(OAuthRequest.id == request_id).with_for_update())
    if ask is None or ask.expires_at <= now() or ask.code_hash or ask.used_at:
        raise HTTPException(410, "This request has expired. Start again from the other app.")
    return ask, await db.get_one(OAuthClient, ask.client_id)


def _back(ask: OAuthRequest, **answer) -> str:
    sep = "&" if "?" in ask.redirect_uri else "?"
    return f"{ask.redirect_uri}{sep}{urlencode({**answer, **({'state': ask.state} if ask.state else {})})}"


@router.get("/api/oauth/requests/{request_id}")
async def asked(request_id: str, user: Person, db: DB):
    ask, client = await _asked(db, request_id)
    return {"app": client.name, "goes_to": urlsplit(ask.redirect_uri).hostname}


@router.post("/api/oauth/requests/{request_id}/approve")
async def approve(request_id: str, user: Person, db: DB):
    ask, _ = await _asked(db, request_id)
    code = secrets.token_urlsafe(32)
    ask.user_id, ask.code_hash, ask.expires_at = user.id, _hash(code), now() + timedelta(minutes=2)
    await db.commit()
    return {"redirect": _back(ask, code=code)}


@router.post("/api/oauth/requests/{request_id}/deny")
async def deny(request_id: str, user: Person, db: DB):
    ask, _ = await _asked(db, request_id)
    ask.used_at = now()
    await db.commit()
    return {"redirect": _back(ask, error="access_denied")}


@router.get("/api/oauth/grants")
async def connected(request: Request, user: Person, db: DB):
    rows = await db.execute(
        select(OAuthGrant, OAuthClient).join(OAuthClient, OAuthClient.id == OAuthGrant.client_id)
        .where(OAuthGrant.user_id == user.id, OAuthGrant.revoked_at.is_(None))
        .order_by(OAuthGrant.created_at.desc())
    )
    apps = [{"id": g.id, "app": c.name, "since": g.created_at} for g, c in rows]
    return {"mcp_url": f"{base_url(request)}/mcp", "apps": apps}


@router.delete("/api/oauth/grants/{grant_id}", status_code=204)
async def disconnect(grant_id: uuid.UUID, user: Person, db: DB):
    done = await db.execute(
        update(OAuthGrant).where(OAuthGrant.id == grant_id, OAuthGrant.user_id == user.id)
        .values(revoked_at=now())
    )
    if not done.rowcount:
        raise HTTPException(404, "No such connection.")
    await db.execute(
        update(AccessToken).where(AccessToken.grant_id == grant_id).values(revoked_at=now())
    )
    await db.commit()
