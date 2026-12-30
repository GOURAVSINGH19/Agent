"""Refunds: through the mock store by default, or through Stripe in test mode."""

from datetime import UTC, datetime, timedelta

import httpx
import stripe

from app.config import get_settings
from app.db.models import Order


def _stripe() -> stripe.StripeClient:
    key = get_settings().stripe_secret_key
    if key is None:
        raise RuntimeError("Set STRIPE_SECRET_KEY to a Stripe test key to issue refunds")
    if not key.get_secret_value().startswith(("sk_test_", "rk_test_")):
        raise RuntimeError("Only Stripe test keys are allowed")
    return stripe.StripeClient(key.get_secret_value())


# Stripe forgets an idempotency key after 24 hours. Older retries look for the refund first.
STRIPE_KEY_LIFETIME = timedelta(hours=23)


async def refund(
    http: httpx.AsyncClient,
    order: Order,
    *,
    amount_cents: int,
    idempotency_key: str,
    first_tried_at: datetime | None = None,
) -> str:
    """Pay money back and return the refund id. Repeating a key never pays twice."""
    if get_settings().payments == "stripe":
        old = (
            first_tried_at is not None and datetime.now(UTC) - first_tried_at > STRIPE_KEY_LIFETIME
        )
        if old and (found := await _find_stripe_refund(order, idempotency_key)):
            return found
        return await _refund_with_stripe(order, amount_cents, idempotency_key)
    response = await http.post(
        "/refunds",
        json={"order_number": order.number, "amount_cents": amount_cents},
        headers={"Idempotency-Key": idempotency_key},
    )
    response.raise_for_status()
    return response.json()["refund_id"]


async def _refund_with_stripe(order: Order, amount_cents: int, idempotency_key: str) -> str:
    client = _stripe()
    if order.payment_intent_id is None:
        raise RuntimeError(f"Order {order.number} has no Stripe payment to refund")
    result = await client.v1.refunds.create_async(
        {
            "payment_intent": order.payment_intent_id,
            "amount": amount_cents,
            "metadata": {"return": idempotency_key},
        },
        {"idempotency_key": idempotency_key},
    )
    return result.id


async def _find_stripe_refund(order: Order, idempotency_key: str) -> str | None:
    """A refund already made for this return, found by the key saved in its metadata."""
    if order.payment_intent_id is None:
        return None
    refunds = await _stripe().v1.refunds.list_async(
        {"payment_intent": order.payment_intent_id, "limit": 100}
    )
    for found in refunds.data:
        if (found.metadata or {}).get("return") == idempotency_key and found.status != "failed":
            return found.id
    return None


async def create_test_payment(amount_cents: int) -> str:
    """Pay with Stripe's test card, so that there is something to refund."""
    result = await _stripe().v1.payment_intents.create_async(
        {
            "amount": amount_cents,
            "currency": "usd",
            "payment_method": "pm_card_visa",
            "confirm": True,
            "automatic_payment_methods": {"enabled": True, "allow_redirects": "never"},
        }
    )
    return result.id
