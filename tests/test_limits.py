"""Card numbers, floods, double sends and the monthly token limit."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.agents.support import HANDOVER
from app.api.chat import OVER_TOKEN_LIMIT
from app.api.limits import CARD_REMOVED, hide_card_numbers, month_start
from app.config import get_settings
from app.db.models import (
    Conversation,
    ConversationStatus,
    Message,
    ReplyTrace,
    Sender,
    Store,
)
from app.db.session import AdminSession
from tests.test_chat import FakeLLM, saved

MAYA = 1


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("my card is 4242 4242 4242 4242 thanks", f"my card is {CARD_REMOVED} thanks"),
        ("4111-1111-1111-1111", CARD_REMOVED),
        ("5555555555554444", CARD_REMOVED),
        ("Where is order 1004?", "Where is order 1004?"),
        ("call me on 0044 7700 900123", "call me on 0044 7700 900123"),  # fails the Luhn check
        ("tracking 1234567890123", "tracking 1234567890123"),
    ],
)
def test_only_valid_card_numbers_are_hidden(text, expected):
    assert hide_card_numbers(text) == expected


def test_the_month_starts_on_the_first():
    from datetime import UTC, datetime

    assert month_start(datetime(2026, 12, 30, 15, 4, tzinfo=UTC)) == datetime(
        2026, 12, 1, tzinfo=UTC
    )


async def test_a_card_number_is_never_saved_or_sent_to_the_model(use_llm, chat):
    llm = use_llm(FakeLLM())
    chat_id, send = await chat(MAYA)
    await send("Refund to 4242 4242 4242 4242 please")
    _, messages = await saved(chat_id)
    assert messages[0] == (Sender.CUSTOMER, f"Refund to {CARD_REMOVED} please")
    assert "4242" not in str(llm.messages)


async def _age_messages_of(user_id):
    """Move this person's earlier messages out of the rate limit's windows."""
    async with AdminSession() as session:
        mine = select(Conversation.id).where(Conversation.user_id == user_id)
        await session.execute(
            update(Message)
            .where(Message.conversation_id.in_(mine))
            .values(created_at=func.now() - timedelta(hours=2))
        )
        await session.commit()


async def test_too_many_messages_are_refused(use_llm, chat, api, login, monkeypatch):
    use_llm(FakeLLM())
    await _age_messages_of(MAYA)
    monkeypatch.setattr(get_settings(), "messages_per_minute", 2)
    headers = await login(MAYA)
    chat_id = (await api.post("/conversations", headers=headers)).json()["id"]
    url = f"/conversations/{chat_id}/messages"
    for text in ("one", "two"):
        assert (await api.post(url, headers=headers, json={"content": text})).status_code == 200
    refused = await api.post(url, headers=headers, json={"content": "three"})
    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "60"
    _, messages = await saved(chat_id)
    assert [m for _, m in messages if m in ("one", "two", "three")] == ["one", "two"]


async def test_the_limit_counts_every_chat_of_the_person(use_llm, api, login, monkeypatch):
    use_llm(FakeLLM())
    await _age_messages_of(MAYA)
    monkeypatch.setattr(get_settings(), "messages_per_hour", 1)
    headers = await login(MAYA)
    for expected in (200, 429):
        chat_id = (await api.post("/conversations", headers=headers)).json()["id"]
        response = await api.post(
            f"/conversations/{chat_id}/messages", headers=headers, json={"content": "hi"}
        )
        assert response.status_code == expected


async def test_the_same_message_twice_is_sent_once(use_llm, chat, api, login):
    use_llm(FakeLLM())
    headers = await login(MAYA)
    chat_id = (await api.post("/conversations", headers=headers)).json()["id"]
    url = f"/conversations/{chat_id}/messages"
    assert (await api.post(url, headers=headers, json={"content": "hello"})).status_code == 200
    again = await api.post(url, headers=headers, json={"content": "hello"})
    assert again.status_code == 409
    assert (await api.post(url, headers=headers, json={"content": "hello?"})).status_code == 200


async def test_a_store_over_its_token_limit_hands_chats_to_a_person(use_llm, chat):
    llm = use_llm(FakeLLM())
    async with AdminSession() as session:
        await session.execute(update(Store).where(Store.id == 1).values(monthly_token_limit=0))
        await session.commit()
    try:
        chat_id, send = await chat(MAYA)
        assert await send("How long do I have?") == HANDOVER
    finally:
        async with AdminSession() as session:
            await session.execute(
                update(Store).where(Store.id == 1).values(monthly_token_limit=5_000_000)
            )
            await session.commit()
    assert llm.prompts == []  # the model was never called
    conversation, messages = await saved(chat_id)
    assert conversation.status is ConversationStatus.WAITING_FOR_HUMAN
    assert messages[-1] == (Sender.AGENT, HANDOVER)
    async with AdminSession() as session:
        trace = await session.scalar(
            select(ReplyTrace).where(ReplyTrace.conversation_id == conversation.id)
        )
    assert trace.error == OVER_TOKEN_LIMIT and trace.model_calls == 0
