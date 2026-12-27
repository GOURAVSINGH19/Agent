"""The single model interface. Agents import `LLM` and `get_llm`, never a provider SDK."""

from collections.abc import AsyncIterator
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal, Protocol, TypedDict

from pydantic import BaseModel

from app.config import get_settings


class ChatMessage(TypedDict):
    role: Literal["user", "assistant"]
    content: str


class LLMError(Exception):
    """The model gave no usable answer. Callers should hand the chat to a person."""


@dataclass
class Usage:
    """What the model calls behind one reply used, added together."""

    model: str | None = None
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


_usage: ContextVar[Usage | None] = ContextVar("usage", default=None)


def track_usage() -> Usage:
    """Count the model calls made from here on in this task."""
    usage = Usage()
    _usage.set(usage)
    return usage


def add_usage(model: str, input_tokens: int, output_tokens: int) -> None:
    """Every `LLM` calls this once per answered request. It does nothing if nobody is counting."""
    if usage := _usage.get():
        usage.model = model
        usage.calls += 1
        usage.input_tokens += input_tokens
        usage.output_tokens += output_tokens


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
    settings = get_settings()
    if settings.llm_provider == "gemini":
        from app.llm.gemini import GeminiLLM

        if settings.gemini_api_key is None:
            raise ValueError("Set GEMINI_API_KEY when LLM_PROVIDER=gemini")
        return GeminiLLM(settings.gemini_model, settings.gemini_api_key.get_secret_value())

    # Imported on first use because loading the SDK slows down every start and reload.
    from app.llm.groq import GroqLLM

    return GroqLLM(settings.llm_model)
