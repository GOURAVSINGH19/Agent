import asyncio
from functools import cached_property, lru_cache
from typing import Protocol

from app.policy.embeddings import MODEL_FOLDER

MODEL = "BAAI/bge-reranker-base"


MIN_SCORE = -6.0


class Reranker(Protocol):
    async def score(self, question: str, passages: list[str]) -> list[float]:
        """Return how well each passage answers the question, higher is better, in order."""
        ...


class LocalReranker:
    @cached_property
    def _model(self):
        # Imported and loaded on first use, because both take a few seconds.
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        return TextCrossEncoder(MODEL, cache_dir=str(MODEL_FOLDER))

    def _score(self, question: str, passages: list[str]) -> list[float]:
        return [float(score) for score in self._model.rerank(question, passages)]

    async def score(self, question: str, passages: list[str]) -> list[float]:
        # The model keeps the processor busy, so it runs in a thread beside the server.
        return await asyncio.to_thread(self._score, question, passages)


@lru_cache
def get_reranker() -> Reranker:
    return LocalReranker()
