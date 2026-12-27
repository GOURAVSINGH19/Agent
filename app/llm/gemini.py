"""Gemini behind the shared `LLM` interface."""

from collections.abc import AsyncIterator
from typing import Any

from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel, ValidationError

from app.llm.client import ChatMessage, LLMError, add_usage


RETRIES = types.HttpRetryOptions(attempts=3, initial_delay=0.5, max_delay=4)


class GeminiLLM:
    def __init__(self, model: str, api_key: str, client: genai.Client | None = None) -> None:
        self._model = model
        self._client = client or genai.Client(
            api_key=api_key, http_options=types.HttpOptions(retry_options=RETRIES)
        )

    @staticmethod
    def _contents(messages: list[ChatMessage]) -> list[types.Content]:
        return [
            types.Content(
                role="model" if message["role"] == "assistant" else "user",
                parts=[types.Part.from_text(text=message["content"])],
            )
            for message in messages
        ]

    def _config(
        self, system: str, schema: type[BaseModel] | None = None
    ) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=16_000,
            response_mime_type="application/json" if schema else None,
            response_schema=self._response_schema(schema) if schema else None,
        )

    @staticmethod
    def _response_schema(schema: type[BaseModel]) -> dict[str, Any]:
        response_schema = schema.model_json_schema()

        def remove_forbid_properties(value: object) -> None:
            if isinstance(value, dict):
                additional_properties = value.pop("additionalProperties", None)
                if additional_properties not in (None, False):
                    raise ValueError(
                        "Gemini Developer API does not support additionalProperties schemas"
                    )
                for child in value.values():
                    remove_forbid_properties(child)
            elif isinstance(value, list):
                for child in value:
                    remove_forbid_properties(child)

        remove_forbid_properties(response_schema)
        return response_schema

    def _record_usage(self, usage: types.GenerateContentResponseUsageMetadata | None) -> None:
        if usage:
            add_usage(
                self._model,
                usage.prompt_token_count or 0,
                usage.candidates_token_count or 0,
            )

    async def stream_text(self, *, system: str, messages: list[ChatMessage]) -> AsyncIterator[str]:
        finish_reason = None
        usage = None
        try:
            stream = await self._client.aio.models.generate_content_stream(
                model=self._model,
                contents=self._contents(messages),
                config=self._config(system),
            )
            async for chunk in stream:
                usage = chunk.usage_metadata or usage
                if chunk.candidates:
                    finish_reason = chunk.candidates[0].finish_reason or finish_reason
                if chunk.text:
                    yield chunk.text
        except APIError as error:
            raise LLMError(f"Model request failed: {type(error).__name__} {error.code}") from error
        self._record_usage(usage)
        if finish_reason != types.FinishReason.STOP:
            raise LLMError(f"Model stopped early: {finish_reason}")

    async def parse[T: BaseModel](
        self, *, system: str, messages: list[ChatMessage], schema: type[T]
    ) -> T:
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=self._contents(messages),
                config=self._config(system, schema),
            )
        except APIError as error:
            raise LLMError(f"Model request failed: {type(error).__name__} {error.code}") from error
        self._record_usage(response.usage_metadata)
        if not response.text:
            raise LLMError("No usable output")
        try:
            return schema.model_validate_json(response.text)
        except ValidationError as error:
            raise LLMError("Model output did not match the schema") from error
