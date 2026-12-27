"""Managers answer the chats that the agent handed to a person."""

import pytest

from app.db.models import Conversation, ConversationStatus, Route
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
