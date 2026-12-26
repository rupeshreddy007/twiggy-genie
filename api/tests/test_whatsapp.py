"""Genie on WhatsApp: the webhook, linking a number, and a whole order by message."""

import asyncio
import hashlib
import hmac
import json
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import httpx
import pytest

from app import whatsapp
from app.auth import find_token
from app.db import Session
from app.genie import Genie
from app.models import ChatSession

from .conftest import WA_PORT, needs_db
from .test_api import account
from .test_genie import Script

pytestmark = needs_db
HOOK = "/whatsapp/webhook"


@pytest.fixture(scope="module")
def meta():
    """Stands in for Meta's Graph API and records every message we send out."""
    sent = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            assert self.headers["Authorization"] == "Bearer wa-token"
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"messages":[{"id":"wamid.out"}]}')

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", WA_PORT), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    yield sent
    server.shutdown()


@pytest.fixture
async def http(base):
    visitor = {"X-Twiggy-Proxy": "test-proxy", "X-Client-IP": uuid.uuid4().hex}
    async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30, headers=visitor) as client:
        yield client


def incoming(phone, body=None, button=None, phone_id="1555000", secret="wa-secret"):
    message = {"from": phone, "id": f"wamid.{uuid.uuid4().hex}"}
    if button:
        message |= {"type": "interactive", "interactive": {"type": "button_reply", "button_reply": {"id": button, "title": "x"}}}
    else:
        message |= {"type": "text", "text": {"body": body}}
    raw = json.dumps({"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": phone_id}, "messages": [message]}}]}]}).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return {"content": raw, "headers": {"X-Hub-Signature-256": sig, "Content-Type": "application/json"}}


async def reply_to(meta, phone):
    for _ in range(60):
        mine = [m for m in meta if m["to"] == phone]
        if mine:
            meta[:] = [m for m in meta if m["to"] != phone]
            return mine[-1]
        await asyncio.sleep(0.05)
    raise AssertionError("no reply was sent")


async def test_only_meta_can_deliver_messages(http, meta):
    ok = await http.get(HOOK, params={"hub.mode": "subscribe", "hub.verify_token": "wa-verify", "hub.challenge": "777"})
    assert ok.status_code == 200 and ok.text == "777"
    assert (await http.get(HOOK, params={"hub.mode": "subscribe", "hub.verify_token": "guess", "hub.challenge": "1"})).status_code == 403
    phone = "919000000001"
    forged = await http.post(HOOK, **incoming(phone, "hello", secret="not-the-secret"))
    assert forged.status_code == 401
    other = await http.post(HOOK, **incoming(phone, "hello", phone_id="another-business"))
    assert other.status_code == 200
    await asyncio.sleep(0.3)
    assert not [m for m in meta if m["to"] == phone]


async def test_a_number_is_linked_by_a_code_from_the_app_and_can_be_unlinked(http, meta):
    phone = f"91{uuid.uuid4().int % 10**10:010d}"
    await http.post(HOOK, **incoming(phone, "I want a dosa"))
    assert "isn't linked" in (await reply_to(meta, phone))["text"]["body"]
    await http.post(HOOK, **incoming(phone, "000000"))
    assert "isn't right" in (await reply_to(meta, phone))["text"]["body"]

    await account(http)
    code = (await http.post("/whatsapp/link")).json()["code"]
    assert (await http.get("/whatsapp")).json()["linked"] is None
    first = incoming(phone, f"link {code}")
    await http.post(HOOK, **first)
    assert (await reply_to(meta, phone))["text"]["body"].startswith("Linked.")
    assert (await http.get("/whatsapp")).json()["linked"] == f"number ending {phone[-4:]}"
    await http.post(HOOK, **first)  # Meta delivers the same message again
    await asyncio.sleep(0.3)
    assert not [m for m in meta if m["to"] == phone]

    await http.post(HOOK, **incoming(phone, "help"))
    assert "where is my order" in (await reply_to(meta, phone))["text"]["body"]
    await http.post(HOOK, **incoming(phone, "a dosa please"))  # no model key on the test server
    assert "isn't available" in (await reply_to(meta, phone))["text"]["body"]
    await http.post(HOOK, **incoming(phone, "UNLINK"))
    assert "Unlinked" in (await reply_to(meta, phone))["text"]["body"]
    assert (await http.get("/whatsapp")).json()["linked"] is None


async def test_an_order_by_message_still_needs_a_yes(base):
    async with httpx.AsyncClient() as h:
        profile = {"diet": "veg", "allergens": [], "city": "Bengaluru"}
        token = (await h.post(f"{base}/api/eval/token", json=profile)).json()["token"]
        orders = lambda: h.get(f"{base}/api/orders", headers={"Authorization": f"Bearer {token}"})
        async with Session() as db:
            user, _ = await find_token(db, token)
        chat = ChatSession(id=uuid.uuid4(), user_id=user.id, state="idle", messages=[])
        say = lambda text, button, *steps: whatsapp.converse(
            Genie(Script(*steps), f"{base}/mcp"), user, token, chat, text, button)

        nothing = await say("", "yes")
        assert "nothing waiting" in nothing[0]["text"]["body"]
        out = await say("a dosa", None, {"dish": "dosa"}, [("add_to_cart", {"dish_id": "D0001"})], [("preview_order", {})])
        card = out[0]["interactive"]
        assert [b["reply"]["id"] for b in card["action"]["buttons"]] == ["yes", "no"]
        assert "Total ₹" in card["body"]["text"] and "Pay the rider" in card["body"]["text"]
        assert (await orders()).json() == []

        await say("", "no")
        assert chat.state == "idle" and (await orders()).json() == []
        await say("a dosa", None, {"dish": "dosa"}, [("preview_order", {})])
        done = await say("", "yes")
        assert "Order #" in done[0]["text"]["body"] and len((await orders()).json()) == 1
