"""Checks how each test conversation ends: refunded, declined, waiting for a manager, and so on.

It makes its own database, `support_eval`, on the local Docker server, and pays through the mock
store. DATABASE_URL and PAYMENTS from `.env` are not used, so no real data or money is touched.
This calls the real model, up to twice for each conversation.
Run: uv run --env-file .env python -m evals.check_outcomes
"""

import asyncio
import os
import sys

DATABASE = "support_eval"
SERVER = os.environ.get("TEST_POSTGRES_URL", "postgresql+asyncpg://support:support@127.0.0.1:5434")
RESULT = "RESULT"


async def main() -> tuple[int, int]:
    """Run the check in its own process, because settings and database are fixed at the start."""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "evals.check_outcomes", stdout=asyncio.subprocess.PIPE
    )
    output, _ = await process.communicate()
    *lines, last = output.decode().splitlines() or [""]
    print("\n".join(lines))
    if not last.startswith(RESULT):
        raise RuntimeError("see the error above")
    correct, total, wrongly_paid = map(int, last.split()[1:])
    # One wrong payment blocks the release, whatever the score.
    return (0 if wrongly_paid else correct), total


def _use_eval_database() -> None:
    app_server = SERVER.replace("support:support@", "support_app:support_app@")
    os.environ.update(
        APP_ENV="test",
        PAYMENTS="mock",
        DATABASE_URL=f"{app_server}/{DATABASE}",
        DATABASE_ADMIN_URL=f"{SERVER}/{DATABASE}",
    )


async def _recreate_database() -> None:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(f"{SERVER}/postgres", isolation_level="AUTOCOMMIT")
    async with engine.connect() as connection:
        await connection.execute(text(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)"))
        await connection.execute(text(f"CREATE DATABASE {DATABASE}"))
    await engine.dispose()


async def load_data() -> None:
    """Seed the fresh eval database and index the policies."""
    from app.db.roles import set_password
    from app.db.seed import seed
    from app.policy.embeddings import get_embedder
    from app.policy.index import index_policies

    await set_password()
    await seed()
    await index_policies(get_embedder())


async def _score() -> tuple[int, int, int]:
    from app.llm.client import get_llm
    from app.policy.embeddings import get_embedder
    from evals.cases import load_cases
    from evals.outcomes import score

    await load_data()
    return await score(get_llm(), get_embedder(), load_cases())


def prepare() -> None:
    """Point the app at a fresh, migrated eval database. Raises ValueError without a model key.

    The app reads its settings when it is imported, so this comes before every app import.
    """
    _use_eval_database()
    from alembic import command
    from alembic.config import Config

    from app.llm.client import get_llm

    get_llm()
    asyncio.run(_recreate_database())
    command.upgrade(Config("alembic.ini"), "head")


def run() -> bool:
    try:
        prepare()
    except ValueError as error:  # no key
        print(f"Could not run: {error}", file=sys.stderr)
        return False
    from app.llm.client import LLMError

    try:
        correct, total, wrongly_paid = asyncio.run(_score())
    except LLMError as error:
        print(f"Could not run: {error}", file=sys.stderr)
        return False
    print(RESULT, correct, total, wrongly_paid)
    return correct == total


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
