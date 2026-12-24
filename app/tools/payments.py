"""Refunds: through the mock store by default, or through Stripe in test mode."""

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


async def refund(
    http: httpx.AsyncClient, order: Order, *, amount_cents: int, idempotency_key: str
) -> str:
    """Pay money back and return the refund id. Repeating a key never pays twice."""
    if get_settings().payments == "stripe":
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
