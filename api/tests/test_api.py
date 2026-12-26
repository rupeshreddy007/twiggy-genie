import json
import uuid

import httpx
import pytest

from app.auth import find_token
from app.db import Session
from app.models import ChatSession
from app.persona import remember

from .conftest import needs_db
from .mailbox import PASSWORD, emailed_code

pytestmark = needs_db  # signs up accounts, so keep it off a deployed server


@pytest.fixture
async def http(base):
    # Each test is its own visitor, so tests don't share a rate limit.
    visitor = {"X-Twiggy-Proxy": "test-proxy", "X-Client-IP": uuid.uuid4().hex}
    async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30, headers=visitor) as client:
        yield client


async def account(http, **extra):
    email = f"{uuid.uuid4().hex}@example.com"
    body = {"email": email, "password": PASSWORD, "city": "Pune", "diet": "veg", **extra}
    reply = await http.post("/auth/signup", json=body)
    assert reply.status_code == 202, reply.text
    reply = await http.post(
        "/auth/verify", json={**reply.json(), "code": await emailed_code(email)}
    )
    assert reply.status_code == 201, reply.text
    http.headers["Authorization"] = f"Bearer {reply.json()['token']}"
    return email, reply.json()["profile"]


async def test_profile_change_blocks_a_previewed_cart(http):
    await account(http)
    found = (await http.get("/search", params={"q": "paneer"})).json()
    dish = found["restaurants"][0]["matching_dishes"][0]
    assert (await http.post("/cart/items", json={"dish_id": dish["dish_id"]})).status_code == 200
    preview = (await http.post("/orders/preview", json={})).json()
    await http.patch("/profile", json={"address": "Somewhere else"})
    placed = await http.post("/orders", json={"confirmation_id": preview["confirmation_id"]})
    assert placed.status_code == 409 and placed.json()["error"]["code"] == "CART_CHANGED"
    await http.patch("/profile", json={"allergens": ["dairy"]})
    again = await http.post("/orders/preview", json={})
    assert again.json()["error"]["code"] == "ALLERGEN_CONFLICT"


async def test_mcp_tokens_can_be_revoked(http, base):
    await account(http)
    token = (await http.post("/tokens")).json()["token"]

    async def ping():
        async with httpx.AsyncClient() as c:
            r = await c.post(
                f"{base}/mcp",
                headers={"Authorization": f"Bearer {token}",
                         "Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            return r.status_code

    assert await ping() == 200
    listed = (await http.get("/tokens")).json()
    assert len(listed) == 1 and "token" not in listed[0]
    assert (await http.delete(f"/tokens/{listed[0]['id']}")).status_code == 204
    assert await ping() == 401


async def test_live_tracking_stream(http):
    await account(http)
    found = (await http.get("/search")).json()
    dish = found["restaurants"][0]["matching_dishes"][0]
    await http.post("/cart/items", json={"dish_id": dish["dish_id"]})
    preview = (await http.post("/orders/preview", json={})).json()
    order = (await http.post("/orders", json={"confirmation_id": preview["confirmation_id"]})).json()
    seen = []
    async with http.stream("GET", f"/orders/{order['order_id']}/events") as stream:
        async for line in stream.aiter_lines():
            if line.startswith("data:"):
                seen.append(json.loads(line[5:])["status"])
                if seen == ["PLACED"]:
                    await http.post(f"/orders/{order['order_id']}/cancel")
    assert seen == ["PLACED", "CANCELLED"]


async def test_nothing_works_without_a_token(http):
    for path in ("/profile", "/cart", "/orders", "/search", "/tokens", "/restaurants/R001/menu"):
        assert (await http.get(path)).status_code == 401


async def test_the_storefront_shows_only_safe_food(http):
    await account(http, diet="veg", allergens=["peanut"], city="Mumbai")
    home = (await http.get("/home")).json()
    for shelf in ("fast", "top", "cheap"):
        dishes = home[shelf]
        assert dishes and all(d["allowed"] and d["diet"] == "veg" for d in dishes)
        assert not any("peanut" in d["allergens"] for d in dishes)
        names = [d["name"].split(" (")[0] for d in dishes]
        assert len(set(names)) == len(names)
    opens = [r["is_open"] for r in home["restaurants"]]
    assert opens == sorted(opens, reverse=True) and len(opens) == 20
    place = next(r for r in home["restaurants"] if r["safe_dishes"])
    menu = (await http.get(f"/restaurants/{place['restaurant_id']}/menu")).json()
    assert place["safe_dishes"] == sum(d["allowed"] for d in menu["dishes"])


async def test_a_refreshed_chat_comes_back_without_a_waiting_order(http):
    _, _ = await account(http)
    me = await find_user(http)
    async with Session() as db:
        db.add(ChatSession(
            user_id=me.id, state="awaiting_yes", pending_confirmation_id="conf_x",
            messages=[{"role": "user", "text": "dosa"}, {"role": "genie", "text": "Say yes"}],
        ))
        await db.commit()
    back = (await http.post("/chat/resume")).json()
    assert [m["text"] for m in back["messages"]] == ["dosa", "Say yes"]
    async with Session() as db:
        chat = await db.get(ChatSession, uuid.UUID(back["session_id"]))
    assert chat.state == "idle" and chat.pending_confirmation_id is None


async def test_notes_can_be_seen_and_forgotten_only_by_their_owner(http):
    await account(http)
    me = await find_user(http)
    async with Session() as db:
        note = await remember(db, me, "Hates coriander")
    assert (await http.get("/persona")).json()["notes"][0]["text"] == "Hates coriander"
    mine = http.headers["Authorization"]
    await account(http)
    assert (await http.get("/persona")).json()["notes"] == []
    await http.delete(f"/persona/notes/{note.id}")
    http.headers["Authorization"] = mine
    assert len((await http.get("/persona")).json()["notes"]) == 1
    assert (await http.delete(f"/persona/notes/{note.id}")).status_code == 204
    assert (await http.get("/persona")).json()["notes"] == []


async def find_user(http):
    async with Session() as db:
        return (await find_token(db, http.headers["Authorization"].removeprefix("Bearer ")))[0]
