"""Managers answer the chats that the agent handed to a person."""

from datetime import timedelta

import pytest
from sqlalchemy import delete, func, select, update

from app.db.models import Conversation, ConversationStatus, Message, Route, Sender
from app.db.session import AdminSession
from app.llm.client import get_llm
from app.main import app
from tests.test_chat import FakeLLM

MAYA, SAM, DANA, OMAR = 1, 2, 3, 5


@pytest.fixture
def start(api, login):
    """Start a chat with one message. Gives its id and the customer's headers."""

    async def _start(user_id, text, route=Route.HUMAN):
        app.dependency_overrides[get_llm] = lambda: FakeLLM(route=route)
        headers = await login(user_id)
        chat_id = (await api.post("/conversations", headers=headers)).json()["id"]
        url = f"/conversations/{chat_id}/messages"
        await api.post(url, headers=headers, json={"content": text})
        return chat_id, headers

    yield _start
    app.dependency_overrides.pop(get_llm, None)


async def waiting(api, headers, *ids):
    """The chats of this test, in the order the manager sees them."""
    response = await api.get("/waiting-chats", headers=headers)
    assert response.status_code == 200
    return [chat for chat in response.json() if chat["id"] in ids]


async def test_a_reply_reaches_the_customer(api, login, start):
    chat_id, maya = await start(MAYA, "Let me talk to a person")
    dana = await login(DANA)
    [chat] = await waiting(api, dana, chat_id)
    assert chat["needs_reply"] and chat["preview"] == "Let me talk to a person"

    url = f"/waiting-chats/{chat_id}/messages"
    assert (await api.get(url, headers=dana)).json()[0]["content"] == "Let me talk to a person"
    sent = await api.post(url, headers=dana, json={"content": "  Hi, this is Dana.  "})
    assert sent.status_code == 201

    messages = (await api.get(f"/conversations/{chat_id}/messages", headers=maya)).json()
    assert messages[-1] == {"sender": "human", "content": "Hi, this is Dana."}

    # It stays with the person: still listed, and the agent does not answer in it.
    [chat] = await waiting(api, dana, chat_id)
    assert not chat["needs_reply"]
    async with AdminSession() as session:
        saved = await session.get(Conversation, chat_id)
        assert saved.status is ConversationStatus.WAITING_FOR_HUMAN

    await api.post(f"/conversations/{chat_id}/messages", headers=maya, json={"content": "Thanks"})
    [chat] = await waiting(api, dana, chat_id)
    assert chat["needs_reply"] and chat["preview"] == "Thanks"


async def test_the_longest_wait_is_first_and_answered_chats_last(api, login, start):
    first, maya = await start(MAYA, "First")
    second, _ = await start(SAM, "Second")
    third, _ = await start(SAM, "Third")
    dana = await login(DANA)
    # Writing again while waiting must not lose the place in the queue.
    await api.post(f"/conversations/{first}/messages", headers=maya, json={"content": "Hello?"})
    await api.post(f"/waiting-chats/{second}/messages", headers=dana, json={"content": "Hi"})
    order = [chat["id"] for chat in await waiting(api, dana, first, second, third)]
    assert order == [first, third, second]


async def test_a_chat_with_the_agent_is_private(api, login, start):
    chat_id, _ = await start(MAYA, "How long do I have?", route=Route.QUESTION)
    dana = await login(DANA)
    assert await waiting(api, dana, chat_id) == []
    url = f"/waiting-chats/{chat_id}/messages"
    assert (await api.get(url, headers=dana)).status_code == 404
    assert (await api.post(url, headers=dana, json={"content": "Hi"})).status_code == 404


async def test_customers_cannot_use_it(api, start):
    chat_id, maya = await start(MAYA, "Let me talk to a person")
    url = f"/waiting-chats/{chat_id}/messages"
    assert (await api.get("/waiting-chats", headers=maya)).status_code == 403
    assert (await api.get(url, headers=maya)).status_code == 403
    assert (await api.post(url, headers=maya, json={"content": "Hi"})).status_code == 403


async def test_another_stores_manager_cannot_see_or_answer(api, login, start):
    chat_id, _ = await start(MAYA, "Let me talk to a person")
    pine = await login(OMAR)
    assert await waiting(api, pine, chat_id) == []
    url = f"/waiting-chats/{chat_id}/messages"
    assert (await api.get(url, headers=pine)).status_code == 404
    assert (await api.post(url, headers=pine, json={"content": "Hi"})).status_code == 404


@pytest.mark.parametrize("content", ["", "   ", "x" * 4001])
async def test_a_reply_needs_text(api, login, start, content):
    chat_id, _ = await start(MAYA, "Let me talk to a person")
    url = f"/waiting-chats/{chat_id}/messages"
    response = await api.post(url, headers=await login(DANA), json={"content": content})
    assert response.status_code == 422


async def test_closing_a_chat_tells_the_customer_and_stops_new_messages(api, login, start):
    chat_id, maya = await start(MAYA, "Let me talk to a person")
    dana = await login(DANA)
    closed = await api.post(f"/waiting-chats/{chat_id}/close", headers=dana)
    assert closed.json() == {"status": "closed"}

    assert await waiting(api, dana, chat_id) == []
    messages = (await api.get(f"/conversations/{chat_id}/messages", headers=maya)).json()
    assert messages[-1]["content"].startswith("Our team closed this chat.")
    [summary] = [
        c for c in (await api.get("/conversations", headers=maya)).json() if c["id"] == chat_id
    ]
    assert summary["status"] == "closed" and not summary["rated"]

    sent = await api.post(
        f"/conversations/{chat_id}/messages", headers=maya, json={"content": "One more thing"}
    )
    assert sent.status_code == 409
    # Closing twice, or after another manager, is refused.
    assert (await api.post(f"/waiting-chats/{chat_id}/close", headers=dana)).status_code == 404


async def test_a_chat_given_back_is_answered_by_the_agent_again(api, login, start):
    chat_id, maya = await start(MAYA, "Let me talk to a person")
    dana = await login(DANA)
    back = await api.post(f"/waiting-chats/{chat_id}/hand-back", headers=dana)
    assert back.json() == {"status": "active"}
    assert await waiting(api, dana, chat_id) == []

    app.dependency_overrides[get_llm] = lambda: FakeLLM(texts=("You have 30 days.",))
    url = f"/conversations/{chat_id}/messages"
    reply = await api.post(url, headers=maya, json={"content": "How long do I have?"})
    assert "You have 30 days." in reply.text
    async with AdminSession() as session:
        saved = await session.get(Conversation, chat_id)
        assert saved.status is ConversationStatus.ACTIVE


async def test_another_store_cannot_close_the_chat(api, login, start):
    chat_id, _ = await start(MAYA, "Let me talk to a person")
    omar = await login(OMAR)
    for action in ("close", "hand-back"):
        response = await api.post(f"/waiting-chats/{chat_id}/{action}", headers=omar)
        assert response.status_code == 404


async def _forget_replies():
    async with AdminSession() as session:
        await session.execute(delete(Message).where(Message.sender == Sender.HUMAN))
        await session.commit()


async def _reply_after(api, dana, chat_id, minutes):
    await api.post(f"/waiting-chats/{chat_id}/messages", headers=dana, json={"content": "Hi"})
    async with AdminSession() as session:
        asked = await session.scalar(
            select(func.max(Message.created_at)).where(
                Message.conversation_id == chat_id, Message.sender == Sender.CUSTOMER
            )
        )
        await session.execute(
            update(Message)
            .where(Message.conversation_id == chat_id, Message.sender == Sender.HUMAN)
            .values(created_at=asked + timedelta(minutes=minutes))
        )
        await session.commit()


async def test_the_wait_time_comes_from_the_stores_own_replies(api, login, start):
    await _forget_replies()
    dana = await login(DANA)
    first, maya = await start(MAYA, "Let me talk to a person")
    await _reply_after(api, dana, first, 10)
    # Too few replies to say how long a wait is: no time is made up.
    found = (await api.get("/conversations/wait-time", headers=maya)).json()
    assert found["typical_minutes"] is None

    for minutes in (8, 12, 10, 30):
        chat_id, _ = await start(MAYA, "Let me talk to a person")
        await _reply_after(api, dana, chat_id, minutes)
    found = (await api.get("/conversations/wait-time", headers=maya)).json()
    assert found["typical_minutes"] == 10
    assert found["chats_waiting"] >= 5
    await _forget_replies()
