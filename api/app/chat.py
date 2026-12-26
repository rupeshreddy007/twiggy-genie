import json
import logging
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import bearer, current_user
from .config import settings
from .db import Session
from .genie import Genie
from .llm import Gemini
from .models import ChatSession, User

log = logging.getLogger("twiggy.chat")
router = APIRouter(prefix="/api/chat")
_busy: set[uuid.UUID] = set()  # one message at a time per user


class ChatIn(BaseModel):
    message: str = Field("", max_length=1000)
    session_id: uuid.UUID | None = None
    via: Literal["text", "voice", "button"] = "text"


async def _load(user: User, session_id: uuid.UUID | None) -> ChatSession:
    if session_id is None:
        return ChatSession(id=uuid.uuid4(), user_id=user.id, state="idle", messages=[])
    async with Session() as db:
        chat = await db.scalar(
            select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user.id)
        )
    if chat is None:
        raise HTTPException(404, "No such chat.")
    return chat


@router.post("")
async def chat(body: ChatIn, request: Request, user: User = Depends(current_user)):
    if not settings.gemini_api_key:
        raise HTTPException(503, "Genie isn't set up on this server yet. Search still works.")
    session = await _load(user, body.session_id)
    if body.via == "button" and session.state == "idle":
        raise HTTPException(409, "There is nothing to confirm.")
    if not body.message.strip() and body.via != "button":
        raise HTTPException(400, "Type a message first.")
    if user.id in _busy:
        raise HTTPException(409, "Genie is still answering your last message.")
    _busy.add(user.id)
    genie = Genie(Gemini())
    token = bearer(request.headers.get("authorization"))

    async def stream():
        try:
            yield _sse({"type": "session", "session_id": str(session.id)})
            message = body.message.strip() or "Confirm"
            async for event in genie.turn(user, token, session, message, body.via):
                yield _sse(event)
        except Exception:
            log.exception("chat turn failed")
            yield _sse({"type": "error", "message": "Something went wrong. Please try again."})
        finally:
            _busy.discard(user.id)
            async with Session() as db:
                await db.merge(session)
                await db.commit()

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse(event: dict) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n"
