"""Online payment through Razorpay. With no keys set, orders are pay-on-delivery only.

The provider only moves money. Whether an order may be placed is still decided by the
confirmation id in the ordering service; a payment can never place an order by itself.
"""

import hashlib
import hmac
import logging

import httpx

from .config import settings
from .errors import Refusal

log = logging.getLogger(__name__)


def enabled() -> bool:
    return bool(settings.razorpay_key_id and settings.razorpay_key_secret)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=settings.razorpay_url, timeout=20,
        auth=(settings.razorpay_key_id, settings.razorpay_key_secret),
    )


async def start(amount: int, receipt: str) -> str:
    """Opens a payment for `amount` rupees and returns the provider's order id."""
    if not enabled():
        raise Refusal("PAYMENT_UNAVAILABLE", "Online payment isn't set up. Pay on delivery.")
    try:
        async with _client() as http:
            reply = await http.post(
                "/orders", json={"amount": amount * 100, "currency": "INR", "receipt": receipt}
            )
            return reply.raise_for_status().json()["id"]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        log.warning("payment could not start: %r", e)
        raise Refusal(
            "PAYMENT_UNAVAILABLE", "Online payment isn't working right now. Pay on delivery."
        ) from None


def signed(order_id: str, payment_id: str, signature: str) -> bool:
    """True if the provider signed this payment for this order with our secret."""
    expected = hmac.new(
        settings.razorpay_key_secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


async def refund(payment_id: str, amount: int) -> str | None:
    """Sends the money back. Returns the refund id, or None if it must be tried again."""
    try:
        async with _client() as http:
            reply = await http.post(f"/payments/{payment_id}/refund", json={"amount": amount * 100})
            return reply.raise_for_status().json()["id"]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        log.error("refund of %s failed and needs a retry: %r", payment_id, e)
        return None
