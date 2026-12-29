"""Load the fake stores, customers and orders. Safe to run again: rows are matched by id."""

import asyncio

from sqlalchemy import text

from app.config import get_settings
from app.db.models import Order, OrderItem, Store, User
from app.db.session import AdminSession, admin_engine
from mock_store.data import ORDERS, STORES, USERS, items, purchased_at


async def seed() -> None:
    if get_settings().app_env == "prod":
        raise SystemExit("Refusing to load fake data when APP_ENV=prod")
    async with AdminSession() as session:
        for store in STORES:
            await session.merge(Store(**store))
        await session.flush()
        for user in USERS:
            await session.merge(User(**user))
        await session.flush()
        for order in ORDERS:
            await session.merge(
                Order(
                    id=order["id"],
                    store_id=order["store_id"],
                    number=order["number"],
                    user_id=order["user_id"],
                    purchased_at=purchased_at(order),
                    tracking_number=order["tracking"],
                    items=[OrderItem(store_id=order["store_id"], **i) for i in items(order)],
                )
            )
        # Fixed ids bypass the sequences, so move them past the seeded rows.
        for table in ("stores", "users", "orders", "order_items"):
            await session.execute(
                text(
                    f"SELECT setval(pg_get_serial_sequence('{table}', 'id'),"
                    f" (SELECT max(id) FROM {table}))"
                )
            )
        await session.commit()


async def main() -> None:
    await seed()
    await admin_engine.dispose()
    print(f"Seeded {len(STORES)} stores, {len(USERS)} users and {len(ORDERS)} orders")


if __name__ == "__main__":
    asyncio.run(main())
