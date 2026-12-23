"""The single model interface. Agents import `LLM` and `get_llm`, never a provider SDK."""

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Literal, Protocol, TypedDict

from pydantic import BaseModel

from app.config import get_settings


class ChatMessage(TypedDict):
    role: Literal["user", "assistant"]
    content: str


class LLMError(Exception):
    """The model gave no usable answer. Callers should hand the chat to a person."""


class LLM(Protocol):
    def stream_text(self, *, system: str, messages: list[ChatMessage]) -> AsyncIterator[str]:
        """Stream a reply for the customer."""
        ...

    async def parse[T: BaseModel](
        self, *, system: str, messages: list[ChatMessage], schema: type[T]
    ) -> T:
        """Return an answer that matches `schema`, such as the router's choice of route."""
        ...


@lru_cache
def get_llm() -> LLM:
    # Imported on first use because loading the SDK slows down every start and reload.
    from app.llm.claude import ClaudeLLM

    return ClaudeLLM(get_settings().llm_model)
