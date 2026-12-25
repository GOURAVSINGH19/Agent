"""Finds the policy passages that fit what the customer is asking."""

from sqlalchemy import select

from app.db.models import PolicyChunk
from app.db.session import store_session
from app.llm.client import ChatMessage
from app.policy.embeddings import Embedder

PASSAGES = 3


def search_text(history: list[ChatMessage]) -> str:
    """The customer's last two messages, so that "And for shoes?" keeps its subject."""
    said = [message["content"] for message in history if message["role"] == "user"]
    return "\n".join(said[-2:])


async def search_policy(embedder: Embedder, store_id: int, text: str) -> list[PolicyChunk]:
    """The passages of this one store that are closest in meaning to `text`, best first."""
    [vector] = await embedder.embed([text])
    async with store_session(store_id) as session:
        passages = await session.scalars(
            select(PolicyChunk)
            .where(PolicyChunk.store_id == store_id)
            .order_by(PolicyChunk.embedding.cosine_distance(vector))
            .limit(PASSAGES)
        )
        found = list(passages)
    if not found:
        raise LookupError(f"Store {store_id} has no policy passages. Run app.policy.index")
    return found
