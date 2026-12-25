"""Give each test order a real payment in Stripe's test mode, so it can be refunded.

Run: uv run --env-file .env python -m app.db.seed_stripe
"""

import asyncio

from sqlalchemy import select

from app.config import get_settings
from app.db.models import Order
from app.db.session import AdminSession, admin_engine
from app.tools.payments import create_test_payment


async def main() -> None:
    if get_settings().app_env == "prod":
        raise SystemExit("Refusing to create test payments when APP_ENV=prod")
    created = 0
    async with AdminSession() as session:
        orders = await session.scalars(select(Order).where(Order.payment_intent_id.is_(None)))
        for order in orders.all():
            total = sum(item.price_cents for item in order.items)
            order.payment_intent_id = await create_test_payment(total)
            await session.commit()
            created += 1
    await admin_engine.dispose()
    print(f"Created {created} test payments")


if __name__ == "__main__":
    asyncio.run(main())
