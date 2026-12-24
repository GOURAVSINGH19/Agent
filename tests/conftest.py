"""Tests use their own database, `support_test`, which is rebuilt on every run."""

import asyncio
import os

TEST_DATABASE = "support_test"
SERVER = os.environ.get("TEST_POSTGRES_URL", "postgresql+asyncpg://support:support@127.0.0.1:5434")
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = f"{SERVER}/{TEST_DATABASE}"

import httpx  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import delete, text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from app.db.models import Approval, ReturnRequest  # noqa: E402
from app.db.seed import seed  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.policy.embeddings import get_embedder  # noqa: E402
from app.policy.index import index_policies  # noqa: E402
from app.tools import store  # noqa: E402
from mock_store import main as mock_store  # noqa: E402
from tests.fakes import FakeEmbedder  # noqa: E402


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
    asyncio.run(seed())
    asyncio.run(index_policies(FakeEmbedder()))


@pytest.fixture
async def api(database):
    app.dependency_overrides[get_embedder] = FakeEmbedder
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
def login(api):
    async def _login(user_id: int) -> dict[str, str]:
        response = await api.post("/auth/dev-login", json={"user_id": user_id})
        assert response.status_code == 200
        return {"Authorization": f"Bearer {response.json()['token']}"}

    return _login


@pytest.fixture
async def shop(database, monkeypatch):
    """The mock store inside the test, with no returns yet. Gives the refunds it has paid."""

    def client(slug: str) -> httpx.AsyncClient:
        transport = httpx.ASGITransport(app=mock_store.app)
        return httpx.AsyncClient(transport=transport, base_url=f"http://store/{slug}")

    async def forget_returns() -> None:
        async with SessionLocal() as session:
            await session.execute(delete(Approval))
            await session.execute(delete(ReturnRequest))
            await session.commit()

    monkeypatch.setattr(store, "client", client)
    mock_store.refunds.clear()
    await forget_returns()
    yield mock_store.refunds
    await forget_returns()
