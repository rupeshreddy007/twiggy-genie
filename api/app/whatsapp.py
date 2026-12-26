"""Genie on WhatsApp, through Meta's Cloud API.

WhatsApp can't speak MCP, so this is a second front door to the same Genie: a message comes in on
a webhook, Genie answers through the MCP tools as on the web, and the reply goes back as text.
An order preview arrives with Confirm and Not yet buttons. The safety rules don't change: the
order is placed by code, only with a valid confirmation id, only after a yes.
"""

import hashlib
import hmac
import json
import logging
import re
import secrets
import time
import uuid
from collections import defaultdict
from datetime import timedelta
from typing import Annotated

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .auth import issue_token
from .chat import KEEP, _busy
from .config import settings
from .db import Session, get_session
from .genie import Genie
from .llm import Gemini
from .models import AccessToken, ChannelLink, ChatSession, LinkCode, SeenMessage, User
from .ordering import now
from .routes import Person

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/whatsapp")
DB = Annotated[AsyncSession, Depends(get_session)]
CODE_TTL = timedelta(minutes=10)
_tries: dict[str, list[float]] = defaultdict(list)  # wrong link codes, per number

NOT_LINKED = (
    "Hi, this is Twiggy Genie. This number isn't linked to a Twiggy account yet. In the Twiggy "
    "app, open You, tap Connect WhatsApp, and send me the 6-digit code it shows."
)
HELP = (
    "Tell me what you'd like to eat, for example \"a light lunch under 300\". I'll show the order "
    "and wait for your yes. You can also ask \"where is my order\" or \"cancel my order\". Send "
    "UNLINK to disconnect this number."
)


def enabled() -> bool:
    s = settings
    return bool(s.whatsapp_token and s.whatsapp_phone_id and s.whatsapp_app_secret)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# ---------------------------------------------------------------- what to say


def text(body: str) -> dict:
    return {"type": "text", "text": {"body": body[:4000]}}


def buttons(body: str, yes: str) -> dict:
    return {
        "type": "interactive",
        "interactive": {
            "type": "button", "body": {"text": body[:1000]},
            "action": {"buttons": [
                {"type": "reply", "reply": {"id": "yes", "title": yes}},
                {"type": "reply", "reply": {"id": "no", "title": "Not yet"}},
            ]},
        },
    }


def _card(preview: dict) -> str:
    lines = [f"*{preview['cart']['restaurant']['name']}*"]
    lines += [f"{i['quantity']} × {i['name']}  ₹{i['line_total']:,}" for i in preview["cart"]["items"]]
    lines += [f"*Total ₹{preview['total']:,}* · about {preview['eta_min']} min",
              f"To: {preview['delivery_address']}", "Pay the rider, cash or UPI"]
    return "\n".join(lines)


async def converse(
    genie: Genie, user: User, token: str, chat: ChatSession, said: str, button: str | None
) -> list[dict]:
    """One incoming message through Genie, as the WhatsApp messages to send back."""
    via = "button" if button == "yes" else "text"
    if button == "yes" and chat.state == "idle":
        return [text("There is nothing waiting for a yes. Tell me what you'd like to order.")]
    message = "No" if button == "no" else said.strip() or "Confirm"
    words, card, order = [], None, None
    async for event in genie.turn(user, token, chat, message, via):
        match event["type"]:
            case "text":
                words.append(event["text"])
            case "preview":
                card = event["preview"]
            case "order":
                order = event["order"]
            case "error":
                words.append(event["message"])
    spoken = "".join(words).strip()
    if chat.state == "awaiting_second_yes":
        return [buttons(spoken or "Please confirm once more.", "Yes, order it")]
    if chat.state == "awaiting_yes" and card:
        return [buttons(f"{_card(card)}\n\n{spoken}".strip(), "Confirm order")]
    if order:
        status = str(order.get("status", "")).replace("_", " ").title()
        spoken += f"\n\nOrder #{str(order['order_id']).removeprefix('ord_')} · ₹{order['total']:,} · {status}"
    return [text(spoken or "Sorry, I didn't catch that. Tell me what you'd like to eat.")]


# ---------------------------------------------------------------- in and out


async def send(to: str, message: dict) -> None:
    body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **message}
    try:
        async with httpx.AsyncClient(timeout=20) as http:
            reply = await http.post(
                f"{settings.whatsapp_url.rstrip('/')}/{settings.whatsapp_phone_id}/messages",
                json=body, headers={"Authorization": f"Bearer {settings.whatsapp_token}"},
            )
            reply.raise_for_status()
    except httpx.HTTPError as e:
        log.error("WhatsApp reply could not be sent: %r", e)


async def _link(db: AsyncSession, phone: str, said: str) -> str:
    """Tries the message as a link code. Five wrong tries lock the number out for ten minutes."""
    code = re.search(r"\b(\d{6})\b", said)
    if not code:
        return NOT_LINKED
    recent = [t for t in _tries[phone] if time.monotonic() - t < 600]
    if len(recent) >= 5:
        return "Too many wrong codes. Wait ten minutes, then get a new code in the app."
    found = await db.scalar(
        select(LinkCode).where(LinkCode.code_hash == _hash(code[1]), LinkCode.expires_at > now())
    )
    if found is None:
        _tries[phone] = [*recent, time.monotonic()]
        return "That code isn't right, or it has expired. Get a new one in the app under You."
    await db.execute(delete(ChannelLink).where(ChannelLink.user_id == found.user_id))
    db.add(ChannelLink(phone=_hash(phone), hint=phone[-4:], user_id=found.user_id))
    await db.execute(delete(LinkCode).where(LinkCode.user_id == found.user_id))
    await db.commit()
    return f"Linked. Your food rules and address from Twiggy apply here too.\n\n{HELP}"


async def handle(phone: str, message_id: str, said: str, button: str | None) -> None:
    async with Session() as db:
        fresh = await db.scalar(
            insert(SeenMessage).values(id=message_id[:200]).on_conflict_do_nothing()
            .returning(SeenMessage.id)
        )
        await db.commit()
        if fresh is None:  # Meta delivers again when it isn't sure: answer once
            return
        link = await db.get(ChannelLink, _hash(phone))
        if link is None:
            return await send(phone, text(await _link(db, phone, said)))
        word = said.strip().lower()
        if word in ("unlink", "stop"):
            await db.delete(link)
            await db.commit()
            return await send(phone, text("Unlinked. This number no longer reaches your Twiggy account."))
        if word in ("help", "hi", "hello", "menu") and button is None:
            return await send(phone, text(HELP))
        if not settings.gemini_api_key:
            return await send(phone, text("Genie isn't available right now. Please use the Twiggy app."))
        user = await db.get_one(User, link.user_id)
        if user.id in _busy:
            return await send(phone, text("One moment, I'm still on your last message."))
        chat = await db.get(ChatSession, link.chat_id) if link.chat_id else None
        if chat is None or chat.created_at < now() - KEEP:
            chat = ChatSession(id=uuid.uuid4(), user_id=user.id, state="idle", messages=[])
        token = issue_token(db, user, "channel", timedelta(minutes=5))
        link.chat_id = chat.id
        await db.commit()
        if chat in db:
            db.expunge(chat)
    _busy.add(user.id)
    try:
        out = await converse(Genie(Gemini()), user, token, chat, said, button)
    except Exception:
        log.exception("WhatsApp turn failed")
        out = [text("Something went wrong on my side. Please try again.")]
    finally:
        _busy.discard(user.id)
        async with Session() as db:
            await db.merge(chat)
            await db.execute(  # the token was only for this one message
                update(AccessToken).where(AccessToken.token_hash == _hash(token)).values(revoked_at=now())
            )
            await db.commit()
    for message in out:
        await send(phone, message)


@router.get("/webhook")
async def verify(request: Request):
    """Meta's one-time check that this address is ours."""
    q = request.query_params
    given = q.get("hub.verify_token", "")
    if (
        settings.whatsapp_verify_token and q.get("hub.mode") == "subscribe"
        and secrets.compare_digest(given.encode(), settings.whatsapp_verify_token.encode())
    ):
        return Response(q.get("hub.challenge", ""), media_type="text/plain")
    raise HTTPException(403, "Wrong verify token.")


@router.post("/webhook")
async def incoming(request: Request, later: BackgroundTasks):
    if not enabled():
        raise HTTPException(503, "WhatsApp isn't set up on this server.")
    raw = await request.body()
    expected = "sha256=" + hmac.new(settings.whatsapp_app_secret.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, request.headers.get("x-hub-signature-256", "")):
        raise HTTPException(401, "Bad signature.")  # not from Meta: do nothing
    try:
        changes = [c["value"] for e in json.loads(raw)["entry"] for c in e["changes"]]
    except (ValueError, KeyError, TypeError):
        return {"ok": True}
    for value in changes:
        if value.get("metadata", {}).get("phone_number_id") != settings.whatsapp_phone_id:
            continue
        for m in value.get("messages", []):
            phone, kind = re.sub(r"\D", "", str(m.get("from", ""))), m.get("type")
            if not phone or not m.get("id"):
                continue
            if kind == "text":
                later.add_task(handle, phone, m["id"], str(m["text"]["body"])[:1000], None)
            elif kind == "interactive" and m["interactive"].get("type") == "button_reply":
                later.add_task(handle, phone, m["id"], "", m["interactive"]["button_reply"]["id"])
            else:  # photos, voice notes, locations
                later.add_task(send, phone, text("I can only read text messages for now."))
    return {"ok": True}  # answer fast; Meta retries anything slower than a few seconds


# ---------------------------------------------------------------- linking, from the web app


@router.get("")
async def status(user: Person, db: DB):
    link = await db.scalar(select(ChannelLink).where(ChannelLink.user_id == user.id))
    return {"enabled": enabled(), "number": settings.whatsapp_number or None,
            "linked": f"number ending {link.hint}" if link else None}


@router.post("/link", status_code=201)
async def start_link(user: Person, db: DB):
    if not enabled():
        raise HTTPException(503, "WhatsApp isn't set up on this server.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    await db.execute(delete(LinkCode).where(LinkCode.user_id == user.id))
    await db.execute(delete(LinkCode).where(LinkCode.expires_at <= now()))
    db.add(LinkCode(code_hash=_hash(code), user_id=user.id, expires_at=now() + CODE_TTL))
    await db.commit()
    return {"code": code, "expires_in": int(CODE_TTL.total_seconds()),
            "number": settings.whatsapp_number or None}


@router.delete("/link", status_code=204)
async def unlink(user: Person, db: DB):
    await db.execute(delete(ChannelLink).where(ChannelLink.user_id == user.id))
    await db.commit()
