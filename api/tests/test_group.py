import uuid

import httpx
import pytest

from .conftest import needs_db
from .test_api import account

pytestmark = needs_db  # signs up accounts, so keep it off a deployed server


@pytest.fixture
async def http(base):
    visitor = {"X-Twiggy-Proxy": "test-proxy", "X-Client-IP": uuid.uuid4().hex}
    async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30, headers=visitor) as client:
        yield client


async def a_mixed_menu(http):
    """An open restaurant near the host with a dish a vegetarian can't have and one they can."""
    places = (await http.get("/home")).json()["restaurants"]
    for p in places:
        if not p["is_open"]:
            continue
        dishes = (await http.get(f"/restaurants/{p['restaurant_id']}/menu")).json()["dishes"]
        veg = [d for d in dishes if d["allowed"]]
        meat = [d for d in dishes if d["diet"] == "nonveg"]
        if veg and meat:
            return p["restaurant_id"], veg[0], meat[0], dishes
    pytest.skip("no restaurant here serves both")


async def friend(http, token, name="Asha", diet="nonveg", allergens=()):
    reply = await http.post(
        f"/g/{token}/join", json={"name": name, "diet": diet, "allergens": list(allergens)}
    )
    assert reply.status_code == 201, reply.text
    return reply.json()["member_token"]


async def test_friends_fill_one_cart_and_only_the_host_can_place_it(http, base):
    await account(http)
    place, veg, meat, _ = await a_mixed_menu(http)
    opened = await http.post("/group", json={"restaurant_id": place})
    assert opened.status_code == 201, opened.text
    token = opened.json()["token"]
    assert (await http.get(f"/g/{token}")).json()["status"] == "open"

    asha, ravi = await friend(http, token), await friend(http, token, "Ravi", "veg")
    # Each friend answers to their own diet: the same dish is fine for one and refused for the other.
    ok = await http.post(f"/gm/{asha}/items", json={"dish_id": meat["dish_id"], "quantity": 2})
    assert ok.status_code == 200, ok.text
    no = await http.post(f"/gm/{ravi}/items", json={"dish_id": meat["dish_id"], "quantity": 1})
    assert no.status_code == 409 and no.json()["error"]["code"] == "DIET_CONFLICT"
    await http.post("/cart/items", json={"dish_id": veg["dish_id"], "quantity": 1})

    cart = (await http.get("/cart")).json()["cart"]
    assert {(i["dish_id"], i["added_by"]) for i in cart["items"]} == {
        (veg["dish_id"], None), (meat["dish_id"], "Asha")}
    assert cart["total"] == veg["price"] + 2 * meat["price"] and not cart["issues"]

    # A friend's token opens nothing but the group: not the cart, not ordering, not MCP.
    as_friend = {"Authorization": f"Bearer {asha}"}
    async with httpx.AsyncClient(base_url=base, timeout=30) as other:
        assert (await other.get("/api/cart", headers=as_friend)).status_code == 401
        assert (await other.post("/api/orders/preview", json={}, headers=as_friend)).status_code == 401
        assert (await other.post("/mcp", json={}, headers=as_friend)).status_code == 401

    # A change by a friend after the preview voids that confirmation.
    first = (await http.post("/orders/preview", json={})).json()
    await http.post(f"/gm/{asha}/items", json={"dish_id": meat["dish_id"], "quantity": 1})
    stale = await http.post("/orders", json={"confirmation_id": first["confirmation_id"]})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "CART_CHANGED"

    again = (await http.post("/orders/preview", json={})).json()
    placed = await http.post("/orders", json={"confirmation_id": again["confirmation_id"]})
    if placed.status_code == 409:  # over the budget or ₹2,000: the host is asked twice
        second = placed.json()["error"]["details"]["confirmation_id"]
        placed = await http.post("/orders", json={"confirmation_id": second})
    assert placed.status_code == 201, placed.text
    order = placed.json()
    assert {(i["dish_id"], i["quantity"]) for i in order["items"]} == {
        (veg["dish_id"], 1), (meat["dish_id"], 1)}
    assert order["total"] == veg["price"] + meat["price"]

    assert (await http.get(f"/gm/{asha}")).json()["status"] == "placed"
    late = await http.post(f"/gm/{asha}/items", json={"dish_id": meat["dish_id"], "quantity": 1})
    assert late.status_code == 410


async def test_a_friends_allergy_and_the_quantity_limit_hold(http):
    await account(http)
    place, veg, _, dishes = await a_mixed_menu(http)
    token = (await http.post("/group", json={"restaurant_id": place})).json()["token"]
    risky = next((d for d in dishes if d["allergens"]), None)
    if risky:
        careful = await friend(http, token, "Meera", "nonveg", [risky["allergens"][0]])
        no = await http.post(f"/gm/{careful}/items", json={"dish_id": risky["dish_id"], "quantity": 1})
        assert no.status_code == 409 and no.json()["error"]["code"] == "ALLERGEN_CONFLICT"
        view = (await http.get(f"/gm/{careful}")).json()
        assert not next(d for d in view["dishes"] if d["dish_id"] == risky["dish_id"])["allowed"]

    hungry = await friend(http, token, "Kabir", "veg")
    assert (await http.post(f"/gm/{hungry}/items", json={"dish_id": veg["dish_id"], "quantity": 12})).status_code == 200
    over = await http.post("/cart/items", json={"dish_id": veg["dish_id"], "quantity": 12})
    assert over.status_code == 400 and over.json()["error"]["code"] == "QUANTITY_INVALID"
    bad = await http.post(f"/g/{token}/join", json={"name": "<b>x</b>", "diet": "veg"})
    assert bad.status_code == 400


async def test_ending_the_group_drops_friends_lines(http):
    await account(http)
    place, veg, meat, _ = await a_mixed_menu(http)
    token = (await http.post("/group", json={"restaurant_id": place})).json()["token"]
    asha = await friend(http, token)
    await http.post(f"/gm/{asha}/items", json={"dish_id": meat["dish_id"], "quantity": 1})
    await http.post("/cart/items", json={"dish_id": veg["dish_id"], "quantity": 1})

    assert (await http.delete("/group")).status_code == 204
    cart = (await http.get("/cart")).json()["cart"]
    assert [i["dish_id"] for i in cart["items"]] == [veg["dish_id"]]
    assert (await http.get(f"/g/{token}")).json()["status"] == "ended"
    gone = await http.post(f"/gm/{asha}/items", json={"dish_id": meat["dish_id"], "quantity": 2})
    assert gone.status_code == 410
    assert (await http.post(f"/g/{token}/join", json={"name": "Late", "diet": "veg"})).status_code == 410
    assert (await http.get("/g/grp_nope")).status_code == 404
