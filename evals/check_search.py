import asyncio
import statistics
from time import perf_counter

from sqlalchemy import select

from app.db.models import Store
from app.db.session import AdminSession, admin_engine, engine
from app.policy.embeddings import get_embedder
from app.policy.reranker import get_reranker
from app.policy.retrieval import PASSAGES, Search, search_policy
from evals.search_questions import questions_for

# One question at a time, so that each search's time is its own and not a queue's.
AT_ONCE = 1
RERANKED = "reranked"


async def main() -> tuple[int, int]:
    async with AdminSession() as session:
        stores = (await session.scalars(select(Store).order_by(Store.id))).all()
    asked = [
        (store, question, right)
        for store in stores
        for question, right in questions_for(store.slug)
    ]
    embedder = get_embedder()
    await embedder.embed(["warm up"])  # loads the model once, before several questions need it

    limit = asyncio.Semaphore(AT_ONCE)

    reranker = get_reranker()
    await reranker.score("warm up", ["warm up"])
    # The three searches, and hybrid search re-ordered by the reranker, which the chat uses.
    ways = {**{search: (search, None) for search in Search}, RERANKED: (Search.HYBRID, reranker)}

    async def ask(store: Store, question: str, way: str) -> tuple[list[str], float]:
        search, way_reranker = ways[way]
        async with limit:
            started = perf_counter()
            passages = await search_policy(embedder, store.id, question, search, way_reranker)
            seconds = perf_counter() - started
        return [passage.heading for passage in passages], seconds

    total = len(asked)
    scores = {}
    for way in ways:
        results = await asyncio.gather(*(ask(store, question, way) for store, question, _ in asked))
        answers = [headings for headings, _ in results]
        ms = statistics.median(seconds for _, seconds in results) * 1000
        first = found = 0
        reciprocal = 0.0
        for (store, question, right), headings in zip(asked, answers, strict=True):
            places = [place for place, heading in enumerate(headings, start=1) if heading in right]
            first += places[:1] == [1]
            found += bool(places)
            reciprocal += 1 / places[0] if places else 0
            if way == RERANKED and places[:1] != [1]:
                wanted = " or ".join(right)
                print(f"{store.slug}: {question}\n    wanted {wanted}, got {headings}")
        scores[way] = first, found, reciprocal / total, ms

    print(f"\n{'Search':<8}  {'first':>9}  {f'best {PASSAGES}':>9}  {'MRR':>5}  {'median':>7}")
    for way, (first, found, mrr, ms) in scores.items():
        print(f"{way:<8}  {first:>3} of {total}  {found:>3} of {total}  {mrr:>5.2f}  {ms:>5.0f}ms")
    await admin_engine.dispose()
    await engine.dispose()
    # The chat uses reranked hybrid search, and the Q&A agent reads all of its passages,
    # so the right one only has to be among them.
    _, found, _, _ = scores[RERANKED]
    return found, total


if __name__ == "__main__":
    asyncio.run(main())
