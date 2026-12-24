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


class BrokenEmbedder:
    async def embed(self, texts):
        raise RuntimeError("the model file is missing")
