"""Outcomes and tools in traces, CSAT ratings and the manager's numbers."""

import pytest
from sqlalchemy import select

from app.agents.return_planner import ReturnDetails
from app.agents.support import Turn, outcome_of
from app.db.models import ReplyTrace, Route
from app.db.session import AdminSession
from tests.test_chat import FakeLLM

MAYA, DANA, PINE_MAYA = 1, 3, 4


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ("The return was accepted. $28.00 for the Cotton T-shirt was refunded to ...", "refunded"),
        ("The return was saved. The refund of $50.00 is waiting for a manager.", "needs_manager"),
        ("The return was declined. The item was bought 30 or more days ago.", "declined"),
        ("The exchange was accepted: the Cotton T-shirt for size L.", "exchanged"),
        ("Nothing was done. This order is not on the customer's account.", "not_found"),
        ("Nothing was done yet. Ask which order or item they want to return.", "asked_for_details"),
        (
            "Nothing was changed. The carrier's live status for order 1004: delivered.",
            "status_given",
        ),
        ("Nothing was done for this message.", "answered"),
    ],
)
def test_the_outcome_is_read_from_the_result(result, expected):
    assert outcome_of(result) == expected


def test_a_handover_and_a_failure_have_their_own_outcomes():
    assert Turn(route=Route.HUMAN).outcome == "handed_off"
    assert Turn(route=Route.HUMAN, error="LLMError: down").outcome == "failed"
    assert Turn(route=Route.QUESTION, not_in_policy=True).outcome == "handed_off"


async def _last_trace(chat_id):
    async with AdminSession() as session:
        return await session.scalar(
            select(ReplyTrace)
            .where(ReplyTrace.conversation_id == chat_id)
            .order_by(ReplyTrace.created_at.desc())
            .limit(1)
        )


async def test_a_trace_keeps_the_outcome_and_the_tools(use_llm, chat, shop):
    details = ReturnDetails(order_number="1001", item="", condition="good", reason="small")
    use_llm(FakeLLM(route=Route.RETURN, details=details, texts=("Done.",)))
    chat_id, send = await chat(MAYA)
    await send("Return order 1001, unworn")
    trace = await _last_trace(chat_id)
    assert trace.outcome == "refunded"
    assert trace.tools == [
        "router",
        "return_planner",
        "submit_return",
        "policy_search",
        "qa",
    ]


async def test_a_chat_is_rated_once(use_llm, chat, api, login):
    use_llm(FakeLLM())
    chat_id, send = await chat(MAYA)
    await send("How long do I have?")
    headers = await login(MAYA)
    url = f"/conversations/{chat_id}/rating"
    assert (await api.post(url, headers=headers, json={"rating": 6})).status_code == 422
    assert (await api.post(url, headers=headers, json={"rating": 5})).status_code == 204
    assert (await api.post(url, headers=headers, json={"rating": 1})).status_code == 409


async def test_only_the_customer_can_rate_their_chat(use_llm, chat, api, login):
    use_llm(FakeLLM())
    chat_id, _ = await chat(MAYA)
    other = await login(PINE_MAYA)
    response = await api.post(f"/conversations/{chat_id}/rating", headers=other, json={"rating": 5})
    assert response.status_code == 404


async def test_managers_see_their_stores_numbers(use_llm, chat, api, login):
    use_llm(FakeLLM())
    chat_id, send = await chat(MAYA)
    await send("How long do I have?")
    await api.post(
        f"/conversations/{chat_id}/rating", headers=await login(MAYA), json={"rating": 4}
    )

    found = (await api.get("/metrics", headers=await login(DANA))).json()
    assert found["chats"] >= 1
    assert 0 <= found["automation_rate"] <= 1
    assert found["ratings"] >= 1 and 1 <= found["csat"] <= 5
    assert found["replies"] >= 1
    assert found["first_text"]["p50_ms"] is not None
    assert found["answer"]["p95_ms"] is not None
    assert found["outcomes"].get("answered", 0) >= 1
    assert found["tokens_this_month"] > 0
    assert found["monthly_token_limit"] == 5_000_000


async def test_customers_cannot_see_the_numbers(api, login):
    assert (await api.get("/metrics", headers=await login(MAYA))).status_code == 403
