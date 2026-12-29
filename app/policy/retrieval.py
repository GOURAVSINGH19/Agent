"""Finds the policy passages that fit what the customer is asking.

Two searches run side by side and their rankings are merged:
- meaning: passages whose embedding is close to the question's, so "send it back" finds
  the Returns passage even though it never says "send";
- words: Postgres full-text search, so an exact term such as "gift card" or "label" finds
  the passage that uses it, even when the embeddings rank it lower.

When a reranker is given, it then reads the question with each of the merged top
passages and puts them in its own order. Its score for the best passage says how well
the policy answers the question at all. See app/policy/reranker.py.
"""

import enum
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PolicyChunk
from app.db.session import store_session
from app.llm.client import ChatMessage
from app.policy.embeddings import Embedder
from app.policy.reranker import Reranker

PASSAGES = 3
# How many passages each search hands to the merge, and the merge to the reranker.
CANDIDATES = 10
# The usual constant for reciprocal rank fusion. A larger value flattens the difference
# between first and tenth place, so neither search can win on its own top result alone.
RRF_K = 60


class Search(enum.StrEnum):
    MEANING = "meaning"
    WORDS = "words"
    HYBRID = "hybrid"


@dataclass
class Found:
    passages: list[PolicyChunk]
    # The reranker's score for the best passage, or None when no reranker was given
    # or nothing was found. Only comparable with other scores of the same model.
    top_score: float | None = None


def search_text(history: list[ChatMessage]) -> str:
    """The customer's last two messages, so that "And for shoes?" keeps its subject."""
    said = [message["content"] for message in history if message["role"] == "user"]
    return "\n".join(said[-2:])


def any_word_query(text: str):
    """A full-text query that matches passages sharing any word with `text`.

    `plainto_tsquery` stems the words and drops ones like "the", but joins them with AND,
    and a passage rarely holds every word of a question. So the ANDs become ORs, and
    the ranking decides which passage shares the most, and the most important, words.
    """
    all_words = cast(func.plainto_tsquery("english", text), Text)
    return func.to_tsquery("english", func.replace(all_words, " & ", " | "))


async def _by_meaning(session: AsyncSession, store_id: int, vector: list[float]) -> list[int]:
    ids = await session.scalars(
        select(PolicyChunk.id)
        .where(PolicyChunk.store_id == store_id)
        .order_by(PolicyChunk.embedding.cosine_distance(vector))
        .limit(CANDIDATES)
    )
    return list(ids)


async def _by_words(session: AsyncSession, store_id: int, text: str) -> list[int]:
    query = any_word_query(text)
    ids = await session.scalars(
        select(PolicyChunk.id)
        .where(PolicyChunk.store_id == store_id, PolicyChunk.search.op("@@")(query))
        .order_by(func.ts_rank(PolicyChunk.search, query).desc(), PolicyChunk.id)
        .limit(CANDIDATES)
    )
    return list(ids)


def fuse(rankings: Sequence[Sequence[int]], k: int = RRF_K) -> list[int]:
    """Reciprocal rank fusion: each ranking gives a passage 1 / (k + its place), and the
    passages are ordered by their total. A passage that both searches like comes first.
    It uses places, not scores, so a cosine distance and a text rank never need comparing.
    """
    scores: dict[int, float] = {}
    for ranking in rankings:
        for place, passage_id in enumerate(ranking, start=1):
            scores[passage_id] = scores.get(passage_id, 0.0) + 1 / (k + place)
    # Ties keep the order of the first ranking, which is the meaning search.
    return sorted(scores, key=lambda passage_id: -scores[passage_id])


async def search_policy(
    embedder: Embedder,
    store_id: int,
    text: str,
    search: Search = Search.HYBRID,
    reranker: Reranker | None = None,
) -> list[PolicyChunk]:
    """The passages of this one store that best fit `text`, best first."""
    return (await find_policy(embedder, store_id, text, search, reranker)).passages


async def find_policy(
    embedder: Embedder,
    store_id: int,
    text: str,
    search: Search = Search.HYBRID,
    reranker: Reranker | None = None,
) -> Found:
    """Like `search_policy`, and also how well the best passage fits, if a reranker says."""
    vector = None if search is Search.WORDS else (await embedder.embed([text]))[0]
    async with store_session(store_id) as session:
        rankings = []
        if vector is not None:
            rankings.append(await _by_meaning(session, store_id, vector))
        if search is not Search.MEANING:
            rankings.append(await _by_words(session, store_id, text))
        best = fuse(rankings)[:CANDIDATES]
        passages = {
            passage.id: passage
            for passage in await session.scalars(
                select(PolicyChunk).where(PolicyChunk.id.in_(best))
            )
        }
        found = [passages[passage_id] for passage_id in best]
    if not found and search is not Search.WORDS:
        raise LookupError(f"Store {store_id} has no policy passages. Run app.policy.index")
    if reranker is not None and found:
        # After the session closes, so the slow model does not hold a database connection.
        scores = await reranker.score(text, [f"{p.heading}\n{p.content}" for p in found])
        order = sorted(range(len(found)), key=lambda i: -scores[i])
        return Found([found[i] for i in order][:PASSAGES], top_score=scores[order[0]])
    return Found(found[:PASSAGES])
