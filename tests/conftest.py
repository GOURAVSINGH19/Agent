"""Tests use their own database, `support_test`, which is rebuilt on every run."""

import asyncio
import os

TEST_DATABASE = "support_test"
SERVER = os.environ.get("TEST_POSTGRES_URL", "postgresql+asyncpg://support:support@127.0.0.1:5434")
os.environ["APP_ENV"] = "test"
# Tests send many messages quickly. The rate limit tests lower these again.
os.environ["MESSAGES_PER_MINUTE"] = "100000"
os.environ["MESSAGES_PER_HOUR"] = "100000"
APP_SERVER = SERVER.replace("support:support@", "support_app:support_app@")
os.environ["DATABASE_URL"] = f"{APP_SERVER}/{TEST_DATABASE}"
os.environ["DATABASE_ADMIN_URL"] = f"{SERVER}/{TEST_DATABASE}"
os.environ["CLERK_ISSUER"] = "https://clerk.test"

import httpx  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import delete, text, update  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from app import clerk  # noqa: E402
from app.db.models import Approval, ExchangeRequest, ReturnRequest, User  # noqa: E402
from app.db.roles import set_password  # noqa: E402
from app.db.seed import seed  # noqa: E402
from app.db.session import AdminSession  # noqa: E402
from app.llm.client import get_llm  # noqa: E402
from app.main import app  # noqa: E402
from app.policy.embeddings import get_embedder  # noqa: E402
from app.policy.index import index_policies  # noqa: E402
from app.policy.reranker import get_reranker  # noqa: E402
from app.tools import store  # noqa: E402
from mock_store import main as mock_store  # noqa: E402
from tests import clerk_fake  # noqa: E402
from tests.fakes import FakeEmbedder, FakeReranker, NoLLM  # noqa: E402


async def _recreate_database() -> None:
    engine = create_async_engine(f"{SERVER}/postgres", isolation_level="AUTOCOMMIT")
    async with engine.connect() as connection:
        await connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DATABASE} WITH (FORCE)"))
        await connection.execute(text(f"CREATE DATABASE {TEST_DATABASE}"))
    await engine.dispose()


@pytest.fixture(scope="session")
def database() -> None:
    asyncio.run(_recreate_database())
    command.upgrade(Config("alembic.ini"), "head")
    asyncio.run(set_password())
    asyncio.run(seed())
    asyncio.run(index_policies(FakeEmbedder()))


@pytest.fixture(autouse=True)
def fake_clerk(monkeypatch):
    """No test talks to Clerk."""
    monkeypatch.setattr(clerk, "signing_key", lambda token: clerk_fake.KEY.public_key())
    monkeypatch.setattr(clerk, "verified_email", clerk_fake.verified_email)


@pytest.fixture
async def unlinked(database):
    """Nobody has signed in yet."""
    async with AdminSession() as session:
        await session.execute(update(User).values(clerk_user_id=None))
        await session.commit()


@pytest.fixture
async def api(database, unlinked):
    app.dependency_overrides[get_embedder] = FakeEmbedder
    app.dependency_overrides[get_reranker] = FakeReranker
    app.dependency_overrides[get_llm] = NoLLM
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
def login(api):
    async def _login(user_id: int) -> dict[str, str]:
        clerk_user_id, _, store = clerk_fake.account(user_id)
        headers = clerk_fake.headers(clerk_user_id, store)
        assert (await api.get("/auth/me", headers=headers)).status_code == 200
        return headers

    return _login


@pytest.fixture
async def shop(database, monkeypatch):
    """The mock store inside the test, with no returns yet. Gives the refunds it has paid."""

    def client(slug: str) -> httpx.AsyncClient:
        transport = httpx.ASGITransport(app=mock_store.app)
        return httpx.AsyncClient(transport=transport, base_url=f"http://store/{slug}")

    async def forget_returns() -> None:
        async with AdminSession() as session:
            await session.execute(delete(Approval))
            await session.execute(delete(ReturnRequest))
            await session.execute(delete(ExchangeRequest))
            await session.commit()

    monkeypatch.setattr(store, "client", client)
    mock_store.refunds.clear()
    await forget_returns()
    yield mock_store.refunds
    await forget_returns()


@pytest.fixture
def use_llm():
    def _use(llm):
        app.dependency_overrides[get_llm] = lambda: llm
        return llm

    yield _use
    app.dependency_overrides.clear()


@pytest.fixture
def chat(api, login):
    """Start a chat as one user and return a function that sends messages to it."""

    async def _chat(user_id):
        headers = await login(user_id)
        chat_id = (await api.post("/conversations", headers=headers)).json()["id"]

        async def send(content):
            url = f"/conversations/{chat_id}/messages"
            return (await api.post(url, headers=headers, json={"content": content})).text

        return chat_id, send

    return _chat
