import json
import uuid

import httpx
import pytest

from .conftest import needs_db

pytestmark = needs_db  # signs up accounts, so keep it off a deployed server


@pytest.fixture
async def http(base):
    async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30) as client:
        yield client


async def account(http, **extra):
    email = f"{uuid.uuid4().hex}@example.com"
    body = {"email": email, "password": "correct horse", "city": "Pune", "diet": "veg", **extra}
    reply = await http.post("/auth/signup", json=body)
    assert reply.status_code == 201, reply.text
    http.headers["Authorization"] = f"Bearer {reply.json()['token']}"
    return email, reply.json()["profile"]


async def test_sign_up_log_in_log_out(http):
    email, profile = await account(http, allergens=["Peanuts"], budget=500, address="12 MG Road")
    assert profile["allergens"] == ["peanut"] and profile["address"] == "12 MG Road"
    good = {"email": email.upper(), "password": "correct horse"}
    assert (await http.post("/auth/login", json=good)).status_code == 200
    bad = {"email": email, "password": "wrong"}
    assert (await http.post("/auth/login", json=bad)).status_code == 401
    assert (await http.post("/auth/signup", json={**good, "city": "Pune", "diet": "veg"})).status_code == 409
    assert (await http.post("/auth/logout")).status_code == 204
    assert (await http.get("/profile")).status_code == 401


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
