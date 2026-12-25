"""Give someone an account at a store. They sign in through Clerk with the same email.

Run: uv run python -m app.db.add_user --store harbor --email you@example.com \
         --name You --role manager
"""

import argparse
import asyncio

from sqlalchemy import func, select

from app.db.models import Role, Store, User
from app.db.session import AdminSession, admin_engine


async def add_user(slug: str, email: str, name: str, role: Role) -> None:
    """Create the account, or change the name and role of the one with this email."""
    async with AdminSession() as session:
        store = await session.scalar(select(Store).where(Store.slug == slug))
        if store is None:
            raise SystemExit(f"There is no store called {slug}")
        user = await session.scalar(
            select(User).where(User.store_id == store.id, func.lower(User.email) == email.lower())
        )
        if user is None:
            session.add(User(store_id=store.id, email=email, name=name, role=role))
        else:
            user.name, user.role = name, role
        await session.commit()


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--store", required=True, help="the store's slug")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", type=Role, choices=list(Role), default=Role.CUSTOMER)
    args = parser.parse_args()
    await add_user(args.store, args.email, args.name, args.role)
    await admin_engine.dispose()
    print(f"{args.email} is a {args.role} of {args.store}")


if __name__ == "__main__":
    asyncio.run(main())
