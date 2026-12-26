"""Help after ordering: cancel with a reason, report a problem, rate, and a note for the rider."""

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import update

from app import ordering
from app.db import Session
from app.models import Order

from .conftest import needs_db

pytestmark = needs_db  # moves an order's clock forward in the database


@pytest.fixture
async def shopper(base):
    async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30) as http:
        profile = {"diet": "veg", "allergens": [], "city": "Bengaluru"}
        token = (await http.post("/eval/token", json=profile)).json()["token"]
        http.headers["Authorization"] = f"Bearer {token}"

        async def order(**extra):
            found = (await http.get("/search", params={"limit": 1})).json()
            dish = found["restaurants"][0]["matching_dishes"][0]["dish_id"]
            await http.post("/cart/items", json={"dish_id": dish, "quantity": 1})
            cid = (await http.post("/orders/preview", json={})).json()["confirmation_id"]
            placed = await http.post("/orders", json={"confirmation_id": cid, **extra})
            assert placed.status_code == 201, placed.text
            return placed.json(), dish

        http.order = order
        yield http


async def delivered(order_id):
    past = ordering.now()
    async with Session() as db:
        await db.execute(update(Order).where(Order.id == order_id).values(
            accepted_at=past, preparing_at=past, out_at=past, delivered_at=past))
        await db.commit()


async def test_note_for_the_rider_and_cancel_reason_are_kept(shopper):
    order, _ = await shopper.order(delivery_note="  Leave at   the door ")
    assert order["delivery_note"] == "Leave at the door"
    gone = await shopper.post(f"/orders/{order['order_id']}/cancel", json={"reason": "Ordered by mistake"})
    assert gone.json()["status"] == "CANCELLED" and gone.json()["cancel_reason"] == "Ordered by mistake"
    again = await shopper.post(f"/orders/{order['order_id']}/cancel")
    assert again.json()["error"]["code"] == "ALREADY_CANCELLED"


async def test_problems_can_be_reported_only_when_they_can_have_happened(shopper):
    order, dish = await shopper.order()
    oid = order["order_id"]
    early = await shopper.post("/issues", json={"order_id": oid, "kind": "missing_item", "dish_ids": [dish]})
    assert early.json()["error"]["code"] == "NOT_DELIVERED"
    late = (await shopper.post("/issues", json={"order_id": oid, "kind": "late"})).json()
    assert late["status"] == "open" and late["ticket_id"].startswith("tkt_")

    await delivered(oid)
    no_items = await shopper.post("/issues", json={"order_id": oid, "kind": "missing_item"})
    assert no_items.json()["error"]["code"] == "ITEMS_NEEDED"
    body = {"order_id": oid, "kind": "missing_item", "dish_ids": [dish, "D9999"], "message": "No sambar"}
    first = (await shopper.post("/issues", json=body)).json()
    assert first["items"] == [order["items"][0]["name"]] and first["message"] == "No sambar"
    assert (await shopper.post("/issues", json=body)).json()["ticket_id"] == first["ticket_id"]
    assert {t["kind"] for t in (await shopper.get("/issues")).json()} == {"late", "missing_item"}
    # Reporting never moves money or changes the order.
    after = (await shopper.get(f"/orders/{oid}")).json()
    assert after["status"] == "DELIVERED" and after["payment_status"] == "paid"


async def test_reports_and_ratings_are_private_to_their_owner(shopper, base):
    order, _ = await shopper.order()
    await delivered(order["order_id"])
    async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30) as other:
        profile = {"diet": "veg", "allergens": [], "city": "Bengaluru"}
        token = (await other.post("/eval/token", json=profile)).json()["token"]
        other.headers["Authorization"] = f"Bearer {token}"
        no = await other.post("/issues", json={"order_id": order["order_id"], "kind": "quality"})
        assert no.json()["error"]["code"] == "ORDER_NOT_FOUND"
        no = await other.post(f"/orders/{order['order_id']}/rating", json={"stars": 1})
        assert no.json()["error"]["code"] == "ORDER_NOT_FOUND"
        assert (await other.get("/issues")).json() == []


async def test_the_order_map_has_both_ends_and_a_rider_only_while_riding(shopper):
    order, _ = await shopper.order()
    m = order["map"]
    assert m["rider"] is None and m["restaurant"] != m["home"] and m["out_at"] < m["arrives_at"]
    soon = ordering.now()
    async with Session() as db:  # out for delivery, halfway there
        await db.execute(update(Order).where(Order.id == order["order_id"]).values(
            accepted_at=soon, preparing_at=soon,
            out_at=soon - timedelta(minutes=5), delivered_at=soon + timedelta(minutes=5)))
        await db.commit()
    riding = (await shopper.get(f"/orders/{order['order_id']}")).json()
    assert riding["status"] == "OUT_FOR_DELIVERY"
    lat = sorted([m["restaurant"]["lat"], riding["map"]["rider"]["lat"], m["home"]["lat"]])
    assert lat[1] == riding["map"]["rider"]["lat"]  # between the two ends
    await delivered(order["order_id"])
    assert (await shopper.get(f"/orders/{order['order_id']}")).json()["map"]["rider"] is None


async def test_rating_needs_a_delivered_order_and_can_be_changed(shopper):
    order, _ = await shopper.order()
    oid = order["order_id"]
    assert order["rating"] is None
    early = await shopper.post(f"/orders/{oid}/rating", json={"stars": 5})
    assert early.json()["error"]["code"] == "NOT_DELIVERED"
    await delivered(oid)
    assert (await shopper.post(f"/orders/{oid}/rating", json={"stars": 6})).status_code == 422
    assert (await shopper.post(f"/orders/{oid}/rating", json={"stars": 4})).json()["rating"] == 4
    assert (await shopper.post(f"/orders/{oid}/rating", json={"stars": 2, "comment": "Cold"})).json()["rating"] == 2
    assert (await shopper.get("/orders")).json()[0]["rating"] == 2
