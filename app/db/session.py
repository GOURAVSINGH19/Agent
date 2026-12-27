"""Database sessions. Row-level security shows a session only the rows of its store.

The store is set for one transaction at a time, because a pooled connection (Neon's pooler)
is handed to someone else when the transaction ends.
"""

from collections.abc import AsyncIterator
from uuid import uuid4

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.config import get_settings

settings = get_settings()

SET_STORE = text("SELECT set_config('app.store_id', :store_id, true)")


def _engine(url: str) -> AsyncEngine:
    options: dict = {}
    # Each test runs in its own event loop, and pooled connections cannot be shared between loops.
    if settings.app_env == "test":
        options["poolclass"] = NullPool
    else:
        options["pool_pre_ping"] = True
    if "-pooler." in url:
        # Behind a pooler, a prepared statement name must not repeat between connections.
        options["connect_args"] = {
            "statement_cache_size": 0,
            "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__",
        }
    return create_async_engine(url, **options)


async def _no_admin_url() -> None:
    raise RuntimeError("Set DATABASE_ADMIN_URL to run migrations and admin commands")


engine = _engine(settings.database_url)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

# The table owner sees every store. Only for migrations, admin commands and tests.
admin_engine = (
    _engine(settings.database_admin_url)
    if settings.database_admin_url
    else create_async_engine("postgresql+asyncpg://", async_creator=_no_admin_url)
)
AdminSession = async_sessionmaker(admin_engine, expire_on_commit=False)


@event.listens_for(Session, "after_begin")
def _set_store(session, transaction, connection) -> None:
    store_id = session.info.get("store_id")
    if store_id is not None:
        connection.execute(SET_STORE, {"store_id": str(store_id)})


def store_session(store_id: int) -> AsyncSession:
    """A session that can only read and write the rows of one store."""
    return SessionLocal(info={"store_id": store_id})


async def use_store(session: AsyncSession, store_id: int) -> None:
    """Limit an open session to one store."""
    session.info["store_id"] = store_id
    if session.in_transaction():
        await session.execute(SET_STORE, {"store_id": str(store_id)})


async def check_role_is_restricted() -> None:
    """Refuse to serve as a database role that row-level security would not apply to."""
    query = text(
        "SELECT rolsuper OR rolbypassrls OR EXISTS ("
        "  SELECT 1 FROM pg_tables WHERE schemaname = 'public'"
        "  AND pg_has_role(current_user, tableowner, 'MEMBER'))"
        " FROM pg_roles WHERE rolname = current_user"
    )
    async with engine.connect() as connection:
        if await connection.scalar(query):
            raise RuntimeError(
                "DATABASE_URL uses a role that can bypass row-level security. "
                "Connect as support_app. See docs/DEPLOY.md."
            )


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
