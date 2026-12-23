"""Checks the Claude client against a fake server, so no key or network is needed."""

import json

import anthropic
import httpx2
import pytest

from app.agents.router import RouteDecision
from app.db.models import Route
from app.llm.claude import ClaudeLLM
from app.llm.client import LLMError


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


async def test_parse_returns_the_schema_and_sends_our_options():
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        return httpx2.Response(200, json=reply('{"route": "order_status"}'))

    decision = await llm(handler).parse(**ASK, schema=RouteDecision)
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

    assert [t async for t in llm(handler).stream_text(**ASK)] == ["On ", "it"]
