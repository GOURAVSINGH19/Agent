import pytest
from sqlalchemy import select

from app.agents.return_planner import ReturnDetails
from app.agents.router import RouteDecision
from app.agents.support import ACKNOWLEDGEMENT, HANDOVER
from app.api.chat import WAITING
from app.db.models import Conversation, ConversationStatus, Message, Route, Sender
from app.db.session import SessionLocal
from app.llm.client import LLMError, get_llm
from app.main import app
from app.policy.embeddings import get_embedder
from app.tools import payments
from tests.fakes import BrokenEmbedder

MAYA, DANA, PINE_MAYA = 1, 3, 4


class FakeLLM:
    """Stands in for Claude: answers instantly, costs nothing and never surprises us."""

    def __init__(
        self, route=Route.QUESTION, texts=("You have ", "30 days."), error=None, details=None
    ):
        self.route, self.texts, self.error, self.details = route, texts, error, details
        self.prompts = []  # every system prompt we were given
        self.messages = []  # the conversation from the last call

    async def parse(self, *, system, messages, schema):
        self.prompts.append(system)
        self.messages = messages
        return RouteDecision(route=self.route) if schema is RouteDecision else self.details

    async def stream_text(self, *, system, messages):
        self.prompts.append(system)
        for text in self.texts:
            yield text
        if self.error:
            raise self.error


@pytest.fixture
def use_llm():
    def _use(llm):
        app.dependency_overrides[get_llm] = lambda: llm
        return llm

    yield _use
    app.dependency_overrides.clear()


@pytest.fixture
def chat(api, login):
    """Start a chat as one user and return a function that sends messages to it."""

    async def _chat(user_id):
        headers = await login(user_id)
        chat_id = (await api.post("/conversations", headers=headers)).json()["id"]

        async def send(content):
            url = f"/conversations/{chat_id}/messages"
            return (await api.post(url, headers=headers, json={"content": content})).text

        return chat_id, send

    return _chat


async def saved(chat_id):
    async with SessionLocal() as session:
        conversation = await session.scalar(select(Conversation).where(Conversation.id == chat_id))
        messages = await session.scalars(
            select(Message).where(Message.conversation_id == chat_id).order_by(Message.id)
        )
        return conversation, [(m.sender, m.content) for m in messages]


async def test_a_question_is_answered_and_saved(use_llm, chat):
    use_llm(FakeLLM())
    chat_id, send = await chat(MAYA)
    assert await send("How long do I have?") == ACKNOWLEDGEMENT + "You have 30 days."

    conversation, messages = await saved(chat_id)
    assert conversation.route is Route.QUESTION
    assert conversation.status is ConversationStatus.ACTIVE
    # The acknowledgement is only for the screen, so it is not saved.
    assert messages == [
        (Sender.CUSTOMER, "How long do I have?"),
        (Sender.AGENT, "You have 30 days."),
    ]


async def test_the_model_sees_earlier_messages(use_llm, chat):
    llm = use_llm(FakeLLM())
    _, send = await chat(MAYA)
    await send("Hello")
    await send("And for shoes?")
    assert [m["role"] for m in llm.messages] == ["user", "assistant", "user"]
    assert llm.messages[-1]["content"] == "And for shoes?"


async def test_the_prompt_holds_only_this_stores_data(use_llm, chat):
    llm = use_llm(FakeLLM())
    _, send = await chat(MAYA)
    await send("Can items be returned?")
    harbor = llm.prompts[-1]
    assert "Harbor Goods" in harbor and "less than 30 days" in harbor
    assert "Cotton T-shirt" in harbor and "bought 5 days ago" in harbor
    assert "Rain jacket" not in harbor  # Pine's order 1001
    assert "Backpack" not in harbor  # Sam's order

    _, send = await chat(PINE_MAYA)
    await send("Can items be returned?")
    pine = llm.prompts[-1]
    assert "Pine Outfitters" in pine and "less than 14 days" in pine
    assert "Rain jacket" in pine and "Cotton T-shirt" not in pine


async def test_a_person_takes_over_and_the_agent_stops(use_llm, chat):
    llm = use_llm(FakeLLM(route=Route.HUMAN))
    chat_id, send = await chat(MAYA)
    assert await send("Let me talk to a person") == ACKNOWLEDGEMENT + HANDOVER

    conversation, _ = await saved(chat_id)
    assert conversation.status is ConversationStatus.WAITING_FOR_HUMAN

    calls = len(llm.prompts)
    assert await send("Hello?") == WAITING
    assert len(llm.prompts) == calls  # the model was not asked again
    _, messages = await saved(chat_id)
    assert messages[-1] == (Sender.CUSTOMER, "Hello?")


@pytest.mark.parametrize("error", [LLMError("model is down"), TypeError("no API key")])
async def test_a_failure_goes_to_a_person(use_llm, chat, error):
    use_llm(FakeLLM(texts=("Let me see",), error=error))
    chat_id, send = await chat(MAYA)
    text = await send("Where is my order?")
    assert text == f"{ACKNOWLEDGEMENT}Let me see\n\n{HANDOVER}"

    conversation, _ = await saved(chat_id)
    assert conversation.status is ConversationStatus.WAITING_FOR_HUMAN


async def test_an_empty_answer_goes_to_a_person(use_llm, chat):
    use_llm(FakeLLM(texts=()))
    _, send = await chat(MAYA)
    assert await send("Hi") == ACKNOWLEDGEMENT + HANDOVER


async def test_a_failed_search_goes_to_a_person(use_llm, chat):
    app.dependency_overrides[get_embedder] = BrokenEmbedder
    use_llm(FakeLLM())
    _, send = await chat(MAYA)
    assert await send("Can I return this?") == ACKNOWLEDGEMENT + HANDOVER


async def test_a_return_is_paid_and_explained(use_llm, chat, shop):
    details = ReturnDetails(order_number="1001", condition="good", reason="too small")
    llm = use_llm(FakeLLM(route=Route.RETURN, details=details, texts=("All done.",)))
    chat_id, send = await chat(MAYA)
    assert await send("Return order 1001, it is unworn") == ACKNOWLEDGEMENT + "All done."

    assert len(shop) == 1
    assert "$28.00 for the Cotton T-shirt was refunded" in llm.prompts[-1]
    conversation, _ = await saved(chat_id)
    assert conversation.route is Route.RETURN

    # The next message sees the return in the list of orders.
    llm.route = Route.QUESTION
    await send("Thanks!")
    assert "return refunded" in llm.prompts[-1]
    assert "Nothing was done for this message." in llm.prompts[-1]


async def test_the_reply_after_a_managers_yes_sees_the_paid_refund(api, login, use_llm, chat, shop):
    details = ReturnDetails(order_number="1002", condition="good", reason="not for me")
    llm = use_llm(FakeLLM(route=Route.RETURN, details=details))
    _, send = await chat(MAYA)
    await send("Return the headphones, they are unused")
    assert "return pending approval" in llm.prompts[-1]

    dana = await login(DANA)
    [approval] = (await api.get("/approvals", headers=dana)).json()
    url = f"/approvals/{approval['id']}/decision"
    await api.post(url, headers=dana, json={"decision": "approved"})

    # The orders and the result must tell the model the same story.
    await send("Is it approved?")
    assert "$120.00 for the Headphones was refunded" in llm.prompts[-1]
    assert "return refunded" in llm.prompts[-1]
    assert "return approved" not in llm.prompts[-1]


@pytest.mark.parametrize(
    ("decision", "expected", "refunds"),
    [("approved", "a manager approved your return", 1), ("rejected", "did not approve", 0)],
)
async def test_the_customer_is_told_what_the_manager_decided(
    api, login, use_llm, chat, shop, decision, expected, refunds
):
    details = ReturnDetails(order_number="1002", condition="good", reason="not for me")
    use_llm(FakeLLM(route=Route.RETURN, details=details))
    chat_id, send = await chat(MAYA)
    await send("Return the headphones, they are unused")

    dana, maya = await login(DANA), await login(MAYA)
    [approval] = (await api.get("/approvals", headers=dana)).json()
    url = f"/approvals/{approval['id']}/decision"
    await api.post(url, headers=dana, json={"decision": decision})

    assert len(shop) == refunds
    latest = (await api.get("/conversations/latest", headers=maya)).json()
    assert latest["id"] == chat_id
    assert expected in latest["messages"][-1]["content"]
    # Nobody else can read the chat.
    url = f"/conversations/{chat_id}/messages"
    assert (await api.get(url, headers=maya)).json() == latest["messages"]
    assert (await api.get(url, headers=dana)).status_code == 404


async def test_a_failed_refund_goes_to_a_person(use_llm, chat, shop, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("the payment service is down")

    monkeypatch.setattr(payments, "refund", broken)
    details = ReturnDetails(order_number="1001", condition="good", reason="too small")
    use_llm(FakeLLM(route=Route.RETURN, details=details))
    _, send = await chat(MAYA)
    assert await send("Return order 1001, it is unworn") == ACKNOWLEDGEMENT + HANDOVER
