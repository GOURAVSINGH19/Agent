"""Asks the policy search real questions and prints where the right passage was found.

This uses the free local model, so it costs nothing.
Run: uv run python -m evals.check_search
"""

import asyncio

from sqlalchemy import select

from app.db.models import Store
from app.db.session import AdminSession, admin_engine, engine
from app.policy.embeddings import get_embedder
from app.policy.retrieval import PASSAGES, search_policy

# Few enough to fit in the database connection pool.
AT_ONCE = 4

QUESTIONS = [
    ("How long do I have to send something back?", "Returns"),
    ("I wore it once, will you still take it?", "Returns"),
    ("What counts as good condition?", "Returns"),
    ("When do I get my money?", "Refunds"),
    ("Will the money go to my card?", "Refunds"),
    ("Why does a manager need to check my refund?", "Refunds"),
    ("Can I get store credit instead of cash?", "Refunds"),
    ("Can I swap this for a bigger size?", "Exchanges"),
    ("I opened the coffee and don't like the taste", "Exchanges"),
    ("Where is my package?", "Order tracking"),
    ("Has my parcel shipped yet?", "Order tracking"),
    ("Can I talk to a human?", "Talking to a person"),
]


async def main() -> tuple[int, int]:
    first = found = 0
    async with AdminSession() as session:
        stores = (await session.scalars(select(Store).order_by(Store.id))).all()
    asked = [(store, question, expected) for store in stores for question, expected in QUESTIONS]
    embedder = get_embedder()
    await embedder.embed(["warm up"])  # loads the model once, before several questions need it

    limit = asyncio.Semaphore(AT_ONCE)

    async def ask(store: Store, question: str) -> list[str]:
        async with limit:
            passages = await search_policy(embedder, store.id, question)
        return [passage.heading for passage in passages]

    answers = await asyncio.gather(*(ask(store, question) for store, question, _ in asked))
    for (store, question, expected), headings in zip(asked, answers, strict=True):
        first += headings[0] == expected
        found += expected in headings
        if headings[0] != expected:
            print(f"{store.slug}: {question}\n    wanted {expected}, got {headings}")
    total = len(asked)
    print(f"Right passage first: {first} of {total}")
    print(f"Right passage in the best {PASSAGES}: {found} of {total}")
    await admin_engine.dispose()
    await engine.dispose()
    # The Q&A agent reads all of these passages, so the right one only has to be among them.
    return found, total


if __name__ == "__main__":
    asyncio.run(main())
