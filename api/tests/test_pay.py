"""Paying for an order, and where it is delivered. The payment provider is a stand-in."""

import hashlib
import hmac
import json
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import httpx
import pytest

from .conftest import PAY_PORT, needs_db
from .test_api import account

pytestmark = needs_db  # needs the stand-in payment provider and signs up accounts


@pytest.fixture
async def http(base):
    visitor = {"X-Twiggy-Proxy": "test-proxy", "X-Client-IP": uuid.uuid4().hex}
    async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30, headers=visitor) as client:
        yield client


@pytest.fixture(scope="module")
def provider():
    """Stands in for Razorpay: hands out order and refund ids and records what it was asked."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body))
            kind = "rfnd" if self.path.endswith("/refund") else "order"
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"id": f"{kind}_{uuid.uuid4().hex[:12]}"}).encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", PAY_PORT), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    yield seen
    server.shutdown()


@pytest.fixture
async def shopper(base):
    async def make(budget=None):
        http = httpx.AsyncClient(base_url=f"{base}/api", timeout=30)
        profile = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": budget}
        token = (await http.post("/eval/token", json=profile)).json()["token"]
        http.headers["Authorization"] = f"Bearer {token}"
        found = (await http.get("/search", params={"limit": 1})).json()
        dish = found["restaurants"][0]["matching_dishes"][0]["dish_id"]
        await http.post("/cart/items", json={"dish_id": dish, "quantity": 1})
        made.append(http)
        return http, dish

    made = []
    yield make
    for http in made:
        await http.aclose()


def proof(order_id, payment_id="pay_abc123", secret="pay-secret"):
    sig = hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return {"order_id": order_id, "payment_id": payment_id, "signature": sig}


async def test_paying_the_rider_is_the_default(shopper):
    http, _ = await shopper()
    assert (await http.get("/pay")).json() == {"cod": True, "online": True, "key_id": "rzp_test_key"}
    cid = (await http.post("/orders/preview", json={})).json()["confirmation_id"]
    order = (await http.post("/orders", json={"confirmation_id": cid})).json()
    assert (order["payment_method"], order["payment_status"]) == ("cod", "due")
    gone = (await http.post(f"/orders/{order['order_id']}/cancel")).json()
    assert gone["payment_status"] == "not_charged"


async def test_online_payment_places_the_order_once_and_cancel_refunds(shopper, provider):
    http, _ = await shopper()
    preview = (await http.post("/orders/preview", json={})).json()
    cid = preview["confirmation_id"]
    started = (await http.post("/payments", json={"confirmation_id": cid})).json()
    assert started["amount"] == preview["total"] * 100 and started["key_id"] == "rzp_test_key"
    assert (await http.get("/orders")).json() == []  # paying is not ordering

    forged = proof(started["order_id"], secret="guess")
    no = await http.post("/orders", json={"confirmation_id": cid, "payment": forged})
    assert no.json()["error"]["code"] == "PAYMENT_INVALID" and (await http.get("/orders")).json() == []

    paid = proof(started["order_id"])
    order = (await http.post("/orders", json={"confirmation_id": cid, "payment": paid})).json()
    assert (order["payment_method"], order["payment_status"]) == ("online", "paid")
    again = await http.post("/orders", json={"confirmation_id": cid, "payment": paid})
    assert again.json()["error"]["code"] == "PAYMENT_USED"
    assert len((await http.get("/orders")).json()) == 1

    gone = (await http.post(f"/orders/{order['order_id']}/cancel")).json()
    assert gone["status"] == "CANCELLED" and gone["payment_status"] == "refunded"
    assert provider[-1] == ("/payments/pay_abc123/refund", {"amount": preview["total"] * 100})


async def test_paid_for_a_cart_that_then_changed_is_refunded_not_ordered(shopper, provider):
    http, dish = await shopper()
    cid = (await http.post("/orders/preview", json={})).json()["confirmation_id"]
    started = (await http.post("/payments", json={"confirmation_id": cid})).json()
    await http.post("/cart/items", json={"dish_id": dish, "quantity": 3, "mode": "set"})
    no = await http.post(
        "/orders", json={"confirmation_id": cid, "payment": proof(started["order_id"], "pay_late")}
    )
    assert no.json()["error"]["code"] == "PAYMENT_REFUNDED"
    assert no.json()["error"]["details"]["original"] == "CART_CHANGED"
    assert (await http.get("/orders")).json() == []
    assert provider[-1][0] == "/payments/pay_late/refund"


async def test_no_money_moves_before_the_second_yes(shopper, provider):
    http, _ = await shopper(budget=50)  # any dish is over this budget
    cid = (await http.post("/orders/preview", json={})).json()["confirmation_id"]
    before = len(provider)
    no = (await http.post("/payments", json={"confirmation_id": cid})).json()["error"]
    assert no["code"] == "SECOND_CONFIRMATION_REQUIRED" and len(provider) == before
    second = no["details"]["confirmation_id"]
    started = (await http.post("/payments", json={"confirmation_id": second})).json()
    order = await http.post(
        "/orders", json={"confirmation_id": second, "payment": proof(started["order_id"])}
    )
    assert order.json()["payment_status"] == "paid"


async def test_a_pin_finds_its_city_and_changes_the_distance(http):
    await account(http)
    far = (await http.post("/location", json={"lat": 0, "lng": 0})).json()
    assert far["serviceable"] is False
    here = (await http.post("/location", json={"lat": 19.08, "lng": 72.88})).json()
    assert here == {"serviceable": True, "city": "Mumbai", "area": None}
    was = {r["restaurant_id"]: r["distance_km"]
           for r in (await http.get("/home")).json()["restaurants"]}
    moved = await http.patch("/profile", json={"lat": 18.56, "lng": 73.78, "address": "Flat 2"})
    assert moved.status_code == 200, moved.text
    now = {r["restaurant_id"]: r["distance_km"]
           for r in (await http.get("/home")).json()["restaurants"]}
    assert now.keys() == was.keys() and now != was
    wrong = await http.patch("/profile", json={"lat": 19.08, "lng": 72.88})
    assert wrong.status_code == 400  # a Mumbai pin while the city is Pune
