"""Splits each store's policy into passages and saves them with their embeddings."""

import asyncio

from sqlalchemy import delete, select

from app.db.models import PolicyChunk, Store
from app.db.session import AdminSession, admin_engine
from app.policy.check import policy_mismatches
from app.policy.embeddings import Embedder, get_embedder
from app.policy.files import POLICY_FOLDER, split_policy


class PolicyMismatch(ValueError):
    """The policy text promises other limits than the store's rules."""


async def index_policies(embedder: Embedder) -> int:
    """Replace the saved passages of every store. Returns how many were saved.

    Nothing is saved when a policy disagrees with its store's limits.
    """
    total = 0
    async with AdminSession() as session:
        stores = (await session.scalars(select(Store))).all()
        texts = {
            store.slug: (POLICY_FOLDER / f"{store.slug}.md").read_text(encoding="utf-8")
            for store in stores
        }
        problems = [
            f"{store.slug}: {problem}"
            for store in stores
            for problem in policy_mismatches(texts[store.slug], store.policy)
        ]
        if problems:
            raise PolicyMismatch("; ".join(problems))
        for store in stores:
            text = texts[store.slug]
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
