"""Give a Harbor Goods customer the four demo orders, so they can try returns in the chat.

Run: uv run --env-file .env python -m app.db.add_demo_orders --email you@example.com

Safe to run again by the same customer: it only refreshes the purchase dates.
"""

import argparse
import asyncio

from sqlalchemy import func, select, text

from app.config import get_settings
from app.db.models import Order, OrderItem, Role, User
from app.db.session import AdminSession, admin_engine
from mock_store.data import DEMO_ORDERS, purchased_at

STORE_ID = DEMO_ORDERS[0]["store_id"]


async def add_demo_orders(email: str) -> None:
    if get_settings().app_env == "prod":
        raise SystemExit("Refusing to load fake data when APP_ENV=prod")
    async with AdminSession() as session:
        user = await session.scalar(
            select(User).where(User.store_id == STORE_ID, func.lower(User.email) == email.lower())
        )
        if user is None or user.role is not Role.CUSTOMER:
            raise SystemExit(f"{email} is not a customer of Harbor Goods. Use app.db.add_user")
        for demo in DEMO_ORDERS:
            order = await session.get(Order, demo["id"])
            if order is None:
                session.add(
                    Order(
                        id=demo["id"],
                        store_id=STORE_ID,
                        number=demo["number"],
                        user_id=user.id,
                        purchased_at=purchased_at(demo),
                        tracking_number=demo["tracking"],
                        items=[OrderItem(store_id=STORE_ID, **demo["item"])],
                    )
                )
            elif (order.user_id, order.number) == (user.id, demo["number"]):
                order.purchased_at = purchased_at(demo)
            else:
                raise SystemExit(f"Order {demo['number']} already belongs to someone else")
        await session.flush()
        # Fixed ids bypass the sequences, so move them past the new rows.
        for table in ("orders", "order_items"):
            await session.execute(
                text(
                    f"SELECT setval(pg_get_serial_sequence('{table}', 'id'),"
                    f" (SELECT max(id) FROM {table}))"
                )
            )
        await session.commit()


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    await add_demo_orders(args.email)
    await admin_engine.dispose()
    print(f"{args.email} has orders {', '.join(o['number'] for o in DEMO_ORDERS)}")


if __name__ == "__main__":
    asyncio.run(main())
