"""Claude behind the `LLM` interface. To use another provider, write a class like this one."""

from collections.abc import AsyncIterator

import anthropic
from pydantic import BaseModel, ValidationError

from app.llm.client import ChatMessage, LLMError, add_usage


class ClaudeLLM:
    def __init__(self, model: str, client: anthropic.AsyncAnthropic | None = None) -> None:
        # With no arguments the SDK finds ANTHROPIC_API_KEY or an `ant auth login` profile.
        self._client = client or anthropic.AsyncAnthropic(timeout=30)
        self._options = {
            "model": model,
            "max_tokens": 16_000,
            # Low effort keeps replies fast. Raise it per call if evals show a need.
            "output_config": {"effort": "low"},
            # If a safety classifier declines, the API retries on a fallback model.
            "betas": ["server-side-fallback-2026-07-01"],
            "fallbacks": "default",
        }

    async def stream_text(self, *, system: str, messages: list[ChatMessage]) -> AsyncIterator[str]:
        try:
            async with self._client.beta.messages.stream(
                system=system, messages=messages, **self._options
            ) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
        except anthropic.APIError as error:
            raise LLMError(f"Model request failed: {type(error).__name__}") from error
        add_usage(final.model, final.usage.input_tokens, final.usage.output_tokens)
        if final.stop_reason != "end_turn":
            raise LLMError(f"Model stopped early: {final.stop_reason}")

    async def parse[T: BaseModel](
        self, *, system: str, messages: list[ChatMessage], schema: type[T]
    ) -> T:
        try:
            response = await self._client.beta.messages.parse(
                system=system, messages=messages, output_format=schema, **self._options
            )
        except anthropic.APIError as error:
            raise LLMError(f"Model request failed: {type(error).__name__}") from error
        except ValidationError as error:
            raise LLMError("Model output did not match the schema") from error
        add_usage(response.model, response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise LLMError(f"No usable output: {response.stop_reason}")
        return response.parsed_output
