"""Groq behind the `LLM` interface. To use another provider, write a class like this one."""

from collections.abc import AsyncIterator
from functools import cached_property

import groq
from pydantic import BaseModel, ValidationError

from app.llm.client import ChatMessage, LLMError


class GroqLLM:
    def __init__(self, model: str, client: groq.AsyncGroq | None = None) -> None:
        self._given_client = client
        self._options = {
            "model": model,
            "max_completion_tokens": 16_000,
            # Low effort keeps replies fast. Raise it if evals show a need.
            "reasoning_effort": "low",
            "include_reasoning": False,
        }

    @cached_property
    def _client(self) -> groq.AsyncGroq:
        # The SDK reads GROQ_API_KEY and raises if it is missing. Creating the client on
        # first use turns that into an LLMError, so the chat still goes to a person.
        return self._given_client or groq.AsyncGroq(timeout=30)

    async def stream_text(self, *, system: str, messages: list[ChatMessage]) -> AsyncIterator[str]:
        finish_reason = None
        try:
            stream = await self._client.chat.completions.create(
                messages=[{"role": "system", "content": system}, *messages],
                stream=True,
                **self._options,
            )
            async with stream:
                async for chunk in stream:
                    if not chunk.choices:
                        continue
                    choice = chunk.choices[0]
                    if choice.delta.content:
                        yield choice.delta.content
                    finish_reason = choice.finish_reason or finish_reason
        except groq.GroqError as error:
            raise LLMError(f"Model request failed: {type(error).__name__}") from error
        if finish_reason != "stop":
            raise LLMError(f"Model stopped early: {finish_reason}")

    async def parse[T: BaseModel](
        self, *, system: str, messages: list[ChatMessage], schema: type[T]
    ) -> T:
        try:
            response = await self._client.chat.completions.create(
                messages=[{"role": "system", "content": system}, *messages],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema.__name__,
                        "strict": True,
                        "schema": schema.model_json_schema(),
                    },
                },
                **self._options,
            )
        except groq.GroqError as error:
            raise LLMError(f"Model request failed: {type(error).__name__}") from error
        choice = response.choices[0]
        if choice.finish_reason != "stop" or not choice.message.content:
            raise LLMError(f"No usable output: {choice.finish_reason}")
        try:
            return schema.model_validate_json(choice.message.content)
        except ValidationError as error:
            raise LLMError("Model output did not match the schema") from error
