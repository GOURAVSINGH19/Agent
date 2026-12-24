"""Turns text into numbers that carry its meaning, with a small model on this computer."""

import asyncio
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Protocol

MODEL = "BAAI/bge-small-en-v1.5"
MODEL_FOLDER = Path(__file__).parents[2] / "models"


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one list of numbers for each text, in the same order."""
        ...


class LocalEmbedder:
    @cached_property
    def _model(self):
        # Imported and loaded on first use, because both take a few seconds.
        from fastembed import TextEmbedding

        return TextEmbedding(MODEL, cache_dir=str(MODEL_FOLDER))

    def _embed(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(texts)]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # The model keeps the processor busy, so it runs in a thread beside the server.
        return await asyncio.to_thread(self._embed, texts)


@lru_cache
def get_embedder() -> Embedder:
    return LocalEmbedder()
