import re
import zlib


class FakeEmbedder:
    """Stands in for the real model: texts that share words get similar numbers."""

    async def embed(self, texts):
        return [self._vector(text) for text in texts]

    def _vector(self, text):
        vector = [0.0] * 384
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode()) % 384] += 1.0
        return vector


class FakeReranker:
    """Stands in for the real model: the passage sharing the most words with the question wins."""

    async def score(self, question, passages):
        asked = set(re.findall(r"\w+", question.lower()))
        return [float(len(asked & set(re.findall(r"\w+", p.lower())))) for p in passages]


class UnsureReranker:
    """Finds no passage that answers anything: every score is far below the gate."""

    async def score(self, question, passages):
        return [-20.0] * len(passages)


class NoLLM:
    """The model for tests that never need one: any call fails, and no API key is read.

    Tests of the chat put their own fake model in its place with `use_llm`.
    """

    model = "no-model"

    async def parse(self, *, system, messages, schema):
        raise AssertionError("This test should not reach the model")

    async def stream_text(self, *, system, messages):
        raise AssertionError("This test should not reach the model")
        yield  # makes this an async generator, like the real one


class BrokenEmbedder:
    async def embed(self, texts):
        raise RuntimeError("the model file is missing")
