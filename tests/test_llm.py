"""Checks the model clients with fakes, so no key or network is needed."""

import json
from types import SimpleNamespace

import anthropic
import groq
import httpx
import httpx2
import pytest
from google import genai
from google.genai import types
from pydantic import SecretStr

from app.agents.router import RouteDecision
from app.db.models import Route
from app.llm.claude import ClaudeLLM
from app.llm.client import LLMError, Usage, track_usage
from app.llm.gemini import RETRIES, GeminiLLM
from app.llm.groq import GroqLLM


def test_get_llm_selects_gemini_from_settings(monkeypatch):
    from app.llm import client as llm_client

    settings = SimpleNamespace(
        llm_provider="gemini",
        gemini_model="gemini-helium",
        gemini_api_key=SecretStr("test"),
    )

    class StubGeminiLLM:
        def __init__(self, model: str, api_key: str):
            self.model = model
            self.api_key = api_key

    monkeypatch.setattr(llm_client, "get_settings", lambda: settings)
    monkeypatch.setattr("app.llm.gemini.GeminiLLM", StubGeminiLLM)
    llm_client.get_llm.cache_clear()
    try:
        llm = llm_client.get_llm()
        assert isinstance(llm, StubGeminiLLM)
        assert llm.model == "gemini-helium"
        assert llm.api_key == "test"
    finally:
        llm_client.get_llm.cache_clear()


def llm(handler) -> ClaudeLLM:
    client = anthropic.AsyncAnthropic(
        api_key="test",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return ClaudeLLM("claude-opus-5-6", client)


def reply(text: str, stop_reason: str = "end_turn") -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-6",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


ASK = {"system": "s", "messages": [{"role": "user", "content": "Where is my order?"}]}


class FakeGeminiModels:
    def __init__(self):
        self.request = None

    async def generate_content(self, **request):
        self.request = request
        return SimpleNamespace(
            text='{"route": "question"}',
            usage_metadata=SimpleNamespace(prompt_token_count=2, candidates_token_count=3),
        )

    async def generate_content_stream(self, **request):
        self.request = request

        async def chunks():
            yield SimpleNamespace(
                text="On ",
                candidates=[SimpleNamespace(finish_reason=None)],
                usage_metadata=None,
            )
            yield SimpleNamespace(
                text="it",
                candidates=[SimpleNamespace(finish_reason=types.FinishReason.STOP)],
                usage_metadata=SimpleNamespace(prompt_token_count=1, candidates_token_count=2),
            )

        return chunks()


def gemini_llm(models: FakeGeminiModels) -> GeminiLLM:
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    return GeminiLLM("gemini-helium", "test", client=client)


async def test_gemini_parse_uses_schema_and_tracks_usage():
    models = FakeGeminiModels()
    usage = track_usage()

    decision = await gemini_llm(models).parse(**ASK, schema=RouteDecision)

    assert decision.route is Route.QUESTION
    assert usage == Usage("gemini-helium", calls=1, input_tokens=2, output_tokens=3)
    assert models.request["contents"][0].role == "user"
    assert models.request["config"].system_instruction == "s"
    assert "additionalProperties" not in models.request["config"].response_schema


async def test_gemini_stream_text_tracks_usage():
    models = FakeGeminiModels()
    usage = track_usage()

    assert [text async for text in gemini_llm(models).stream_text(**ASK)] == ["On ", "it"]
    assert usage == Usage("gemini-helium", calls=1, input_tokens=1, output_tokens=2)


def busy_gemini(failures: int) -> tuple[GeminiLLM, list]:
    """The real SDK, against a server that is busy for the first requests."""
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) <= failures:
            return httpx.Response(503, json={"error": {"code": 503, "status": "UNAVAILABLE"}})
        part = {"text": '{"route": "question"}'}
        answer = {"candidates": [{"content": {"parts": [part]}, "finishReason": "STOP"}]}
        if "stream" in request.url.path:
            return httpx.Response(200, text=f"data: {json.dumps(answer)}\n\n")
        return httpx.Response(200, json=answer)

    options = types.HttpOptions(
        retry_options=RETRIES.model_copy(update={"initial_delay": 0, "max_delay": 0, "jitter": 0}),
        httpx_async_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    client = genai.Client(api_key="test", http_options=options)
    return GeminiLLM("gemini-helium", "test", client=client), requests


async def test_a_busy_gemini_is_asked_again():
    gemini, requests = busy_gemini(failures=2)
    assert (await gemini.parse(**ASK, schema=RouteDecision)).route is Route.QUESTION
    assert len(requests) == 3

    gemini, requests = busy_gemini(failures=2)
    assert [t async for t in gemini.stream_text(**ASK)] == ['{"route": "question"}']
    assert len(requests) == 3


async def test_a_gemini_that_stays_busy_is_given_up_after_3_tries():
    gemini, requests = busy_gemini(failures=99)
    with pytest.raises(LLMError, match="ServerError 503"):
        await gemini.parse(**ASK, schema=RouteDecision)
    assert len(requests) == RETRIES.attempts == 3


def test_our_gemini_client_retries():
    client = GeminiLLM("gemini-helium", "test")._client
    assert client._api_client._http_options.retry_options == RETRIES


async def test_parse_returns_the_schema_and_sends_our_options():
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        return httpx2.Response(200, json=reply('{"route": "order_status"}'))

    usage = track_usage()
    decision = await llm(handler).parse(**ASK, schema=RouteDecision)
    assert usage == Usage("claude-opus-5-6", calls=1, input_tokens=1, output_tokens=1)
    assert decision.route is Route.ORDER_STATUS
    assert sent["model"] == "claude-opus-5-6"
    assert sent["fallbacks"] == "default"
    assert sent["output_config"]["effort"] == "low"
    assert sent["output_config"]["format"]["type"] == "json_schema"


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(200, json=reply('{"route": "refund_everything"}')),
        httpx2.Response(200, json=reply("", stop_reason="refusal")),
        httpx2.Response(500, json={"type": "error", "error": {"type": "api_error"}}),
    ],
)
async def test_unusable_answers_raise_one_error_type(response):
    with pytest.raises(LLMError):
        await llm(lambda _: response).parse(**ASK, schema=RouteDecision)


async def test_stream_text():
    message = {**reply(""), "content": [], "stop_reason": None}
    events = [
        {"type": "message_start", "message": message},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "On "}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "it"}},
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 2},
        },
        {"type": "message_stop"},
    ]
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    headers = {"content-type": "text/event-stream"}

    def handler(_):
        return httpx2.Response(200, text=body, headers=headers)

    usage = track_usage()
    assert [t async for t in llm(handler).stream_text(**ASK)] == ["On ", "it"]
    assert usage == Usage("claude-opus-5-6", calls=1, input_tokens=1, output_tokens=2)


GROQ_USAGE = {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}


def groq_llm(response: httpx.Response) -> GroqLLM:
    transport = httpx.MockTransport(lambda _: response)
    http = httpx.AsyncClient(transport=transport)
    return GroqLLM("gpt-oss", groq.AsyncGroq(api_key="test", max_retries=0, http_client=http))


async def test_groq_counts_the_tokens_of_a_parsed_answer():
    message = {"role": "assistant", "content": '{"route": "question"}'}
    body = {
        "id": "1",
        "object": "chat.completion",
        "created": 0,
        "model": "gpt-oss",
        "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
        "usage": GROQ_USAGE,
    }
    usage = track_usage()
    decision = await groq_llm(httpx.Response(200, json=body)).parse(**ASK, schema=RouteDecision)
    assert decision.route is Route.QUESTION
    assert usage == Usage("gpt-oss", calls=1, input_tokens=7, output_tokens=3)


async def test_groq_counts_the_tokens_of_a_stream():
    def chunk(delta, finish_reason=None, **extra):
        choice = {"index": 0, "delta": delta, "finish_reason": finish_reason}
        kind = "chat.completion.chunk"
        chunk = {"id": "1", "object": kind, "created": 0, "model": "gpt-oss", "choices": [choice]}
        return f"data: {json.dumps(chunk | extra)}\n\n"

    body = (
        chunk({"content": "On "}, x_groq={"id": "req_1"})
        + chunk({"content": "it"})
        + chunk({}, "stop", x_groq={"id": "req_1", "usage": GROQ_USAGE})
        + "data: [DONE]\n\n"
    )
    response = httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    usage = track_usage()
    assert [t async for t in groq_llm(response).stream_text(**ASK)] == ["On ", "it"]
    assert usage == Usage("gpt-oss", calls=1, input_tokens=7, output_tokens=3)
