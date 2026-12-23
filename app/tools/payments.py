"""Refunds through Stripe, in test mode only."""

import stripe

from app.config import get_settings


def _client() -> stripe.StripeClient:
    key = get_settings().stripe_secret_key
    if key is None:
        raise RuntimeError("Set STRIPE_SECRET_KEY to a Stripe test key to issue refunds")
    if not key.get_secret_value().startswith(("sk_test_", "rk_test_")):
        raise RuntimeError("Only Stripe test keys are allowed")
    return stripe.StripeClient(key.get_secret_value())


async def refund(*, payment_intent_id: str, amount_cents: int, idempotency_key: str) -> str:
    """Refund a payment and return the refund id. Repeating a key never pays twice."""
    result = await _client().v1.refunds.create_async(
        {"payment_intent": payment_intent_id, "amount": amount_cents},
        {"idempotency_key": idempotency_key},
    )
    return result.id
