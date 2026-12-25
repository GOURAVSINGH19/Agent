"""Splits each store's policy into passages and saves them with their embeddings."""

import asyncio
from pathlib import Path

from sqlalchemy import delete, select

from app.db.models import PolicyChunk, Store
from app.db.session import AdminSession, admin_engine
from app.policy.embeddings import Embedder, get_embedder

POLICY_FOLDER = Path(__file__).with_name("stores")


def split_policy(text: str) -> list[tuple[str, str]]:
    """Return a (heading, content) pair for each `## ` part of a policy file."""
    parts = []
    for part in ("\n" + text).split("\n## ")[1:]:
        heading, _, content = part.partition("\n")
        parts.append((heading.strip(), content.strip()))
    return parts


async def index_policies(embedder: Embedder) -> int:
    """Replace the saved passages of every store. Returns how many were saved."""
    total = 0
    async with AdminSession() as session:
        for store in (await session.scalars(select(Store))).all():
            text = (POLICY_FOLDER / f"{store.slug}.md").read_text(encoding="utf-8")
            parts = split_policy(text)
            vectors = await embedder.embed([f"{heading}\n{content}" for heading, content in parts])

            await session.execute(delete(PolicyChunk).where(PolicyChunk.store_id == store.id))
            session.add_all(
                PolicyChunk(store_id=store.id, heading=heading, content=content, embedding=vector)
                for (heading, content), vector in zip(parts, vectors, strict=True)
            )
            total += len(parts)
        await session.commit()
    return total


async def main() -> None:
    total = await index_policies(get_embedder())
    await admin_engine.dispose()
    print(f"Saved {total} policy passages")


if __name__ == "__main__":
    asyncio.run(main())
