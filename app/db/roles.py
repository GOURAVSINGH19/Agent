"""Let the API's database role sign in, with the password from DATABASE_URL.

Run after the migrations: uv run python -m app.db.roles
"""

import asyncio

from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.db.session import admin_engine

APP_ROLE = "support_app"


async def set_password() -> None:
    url = make_url(get_settings().database_url)
    if url.username != APP_ROLE or not url.password:
        raise SystemExit(f"DATABASE_URL must use the user {APP_ROLE} and have a password")
    async with admin_engine.begin() as connection:
        # ALTER ROLE takes no parameters, so Postgres does the quoting first.
        statement = await connection.scalar(
            text(
                "SELECT format('ALTER ROLE %I WITH LOGIN PASSWORD %L',"
                " CAST(:role AS text), CAST(:password AS text))"
            ),
            {"role": APP_ROLE, "password": url.password},
        )
        await connection.exec_driver_sql(statement)


async def main() -> None:
    await set_password()
    await admin_engine.dispose()
    print(f"{APP_ROLE} can sign in")


if __name__ == "__main__":
    asyncio.run(main())
