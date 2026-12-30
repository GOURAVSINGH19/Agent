"""Who may sign in, and what the database shows when a query forgets its store filter."""

from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError

from app.config import Settings
from app.db import session as db
from app.db.add_user import add_user
from app.db.models import Conversation, Order, PolicyChunk, Role, Store, User
from app.db.session import AdminSession, SessionLocal, store_session
from tests import clerk_fake

HARBOR, PINE = 1, 2
MAYA, DANA = 1, 3


async def stores_seen(session, model) -> set[int]:
    column = Store.id if model is Store else model.store_id
    return set(await session.scalars(select(column)))


@pytest.mark.parametrize("model", [Store, User, Order, PolicyChunk])
async def test_a_query_without_a_filter_sees_only_its_store(database, model):
    async with store_session(PINE) as session:
        assert await stores_seen(session, model) == {PINE}
    async with SessionLocal() as session:
        assert await stores_seen(session, model) == set()


async def test_the_store_is_set_again_after_a_commit(database):
    async with store_session(HARBOR) as session:
        assert await stores_seen(session, Order) == {HARBOR}
        await session.commit()
        assert await stores_seen(session, Order) == {HARBOR}


async def test_the_store_does_not_stay_on_the_connection(database):
    async with db.engine.connect() as connection:
        async with connection.begin():
            await connection.execute(db.SET_STORE, {"store_id": str(HARBOR)})
        assert await connection.scalar(text("SELECT count(*) FROM orders")) == 0


async def test_another_stores_rows_cannot_be_written(database):
    async with store_session(PINE) as session:
        session.add(Conversation(store_id=HARBOR, user_id=MAYA))
        with pytest.raises(DBAPIError, match="row-level security"):
            await session.flush()


async def test_another_stores_rows_cannot_be_changed(database):
    async with store_session(PINE) as session:
        changed = await session.execute(
            update(User).where(User.store_id == HARBOR).values(clerk_user_id="x")
        )
        assert changed.rowcount == 0


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE users SET role = 'manager'",
        # Managers change the limits through the API, but never a store's name, address or
        # token limit, and never sign someone in by hand.
        "UPDATE stores SET slug = 'taken'",
        "UPDATE stores SET monthly_token_limit = 999999999",
        "INSERT INTO users (store_id, email, name, role, clerk_user_id)"
        " VALUES (1, 'x@y.z', 'X', 'manager', 'user_x')",
        "DELETE FROM users",
        "DELETE FROM return_requests",
    ],
)
async def test_the_app_role_has_no_more_rights_than_it_needs(database, statement):
    async with store_session(HARBOR) as session:
        with pytest.raises(DBAPIError, match="permission denied"):
            await session.execute(text(statement))


async def test_the_app_will_not_run_as_a_role_that_skips_the_policies(database, monkeypatch):
    await db.check_role_is_restricted()
    monkeypatch.setattr(db, "engine", db.admin_engine)
    with pytest.raises(RuntimeError, match="row-level security"):
        await db.check_role_is_restricted()


async def test_bad_tokens_are_refused(api):
    stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    past = datetime.now(UTC) - timedelta(minutes=5)
    for changes in (
        {"key": stranger},
        {"exp": past},
        {"iss": "https://someone-else.test"},
        {"azp": "https://evil.example"},
    ):
        headers = clerk_fake.headers("user_1", "harbor", **changes)
        assert (await api.get("/auth/me", headers=headers)).status_code == 401, changes


async def test_the_first_sign_in_links_the_account(api, login):
    headers = await login(DANA)
    me = (await api.get("/auth/me", headers=headers)).json()
    assert (me["name"], me["role"], me["store_name"]) == ("Dana", "manager", "Harbor Goods")
    async with AdminSession() as session:
        assert (await session.get_one(User, DANA)).clerk_user_id == "user_3"


@pytest.mark.parametrize("store", ["pine", "nowhere", ""])
async def test_there_is_no_access_to_a_store_without_an_account(api, store):
    headers = clerk_fake.headers("user_3", store)  # Dana works at Harbor only
    assert (await api.get("/orders", headers=headers)).status_code == 403
    assert (await api.get("/approvals", headers=headers)).status_code == 403


async def test_an_unverified_email_links_nothing(api):
    # Clerk gives no email for someone who has not proven one.
    headers = clerk_fake.headers("user_unverified", "harbor")
    assert (await api.get("/auth/me", headers=headers)).status_code == 403


async def test_a_linked_account_cannot_be_taken_over(api, login, monkeypatch):
    await login(DANA)
    monkeypatch.setitem(clerk_fake.EMAILS, "user_intruder", "dana@example.com")
    headers = clerk_fake.headers("user_intruder", "harbor")
    assert (await api.get("/auth/me", headers=headers)).status_code == 403


async def test_the_test_sign_in_is_gone(api):
    assert (await api.get("/auth/dev-users")).status_code == 404
    assert (await api.post("/auth/dev-login", json={"user_id": 1})).status_code == 404


async def test_a_manager_can_be_added(api, monkeypatch):
    await add_user("pine", "New@Example.com", "Noor", Role.MANAGER)
    await add_user("pine", "new@example.com", "Noor K", Role.MANAGER)
    async with AdminSession() as session:
        count = select(func.count()).select_from(User).where(User.name.like("Noor%"))
        assert await session.scalar(count) == 1
    monkeypatch.setitem(clerk_fake.EMAILS, "user_noor", "new@example.com")
    me = await api.get("/auth/me", headers=clerk_fake.headers("user_noor", "pine"))
    assert me.json()["role"] == "manager"
    async with AdminSession() as session:
        await session.execute(text("DELETE FROM users WHERE name LIKE 'Noor%'"))
        await session.commit()


def test_a_neon_connection_string_is_accepted():
    settings = Settings(
        database_url="postgresql://support_app:p%40ss@ep-x-pooler.neon.tech/db"
        "?sslmode=require&channel_binding=require"
    )
    assert settings.database_url == (
        "postgresql+asyncpg://support_app:p%40ss@ep-x-pooler.neon.tech/db?ssl=require"
    )


def test_there_is_no_default_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(ValueError, match="database_url"):
        Settings()


async def test_limits_changed_in_one_store_never_reach_another(database):
    async with store_session(HARBOR) as session:
        changed = await session.execute(
            text("UPDATE stores SET return_window_days = return_window_days WHERE id = :pine"),
            {"pine": PINE},
        )
        assert changed.rowcount == 0
