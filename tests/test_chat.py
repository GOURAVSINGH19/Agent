import pytest
from sqlalchemy import select

from app.agents.exchange_planner import ExchangeDetails
from app.agents.reply_check import CLAIMED_REFUND
from app.agents.return_planner import ReturnDetails
from app.agents.router import RouteDecision
from app.agents.support import ACKNOWLEDGEMENT, HANDOVER, NOT_IN_POLICY, policy_answers
from app.api.chat import WAITING
from app.db.models import Conversation, ConversationStatus, Message, ReplyTrace, Route, Sender
from app.db.session import AdminSession, store_session
from app.llm.client import LLMError, add_usage, get_llm
from app.main import app
from app.policy.embeddings import get_embedder
from app.policy.reranker import MIN_SCORE, get_reranker
from app.tools import payments
from tests.fakes import BrokenEmbedder, UnsureReranker

MAYA, DANA, PINE_MAYA = 1, 3, 4


class FakeLLM:
    """Stands in for Claude: answers instantly, costs nothing and never surprises us."""

    def __init__(
        self, route=Route.QUESTION, texts=("You have ", "30 days."), error=None, details=None
    ):
        self.route, self.texts, self.error, self.details = route, texts, error, details
        self.model = "fake-model"
        self.prompts = []  # every system prompt we were given
        self.messages = []  # the conversation from the last call

    async def parse(self, *, system, messages, schema):
        self.prompts.append(system)
        self.messages = messages
        add_usage(self.model, 100, 5)
        return RouteDecision(route=self.route) if schema is RouteDecision else self.details

    async def stream_text(self, *, system, messages):
        self.prompts.append(system)
        for text in self.texts:
            yield text
        if self.error:
            raise self.error
        add_usage(self.model, 200, 20)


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
    async with AdminSession() as session:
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
    # Half a reply was never checked, so none of it is sent.
    assert text == ACKNOWLEDGEMENT + HANDOVER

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
    details = ReturnDetails(item="", order_number="1001", condition="good", reason="too small")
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


async def test_an_exchange_is_accepted_and_explained(use_llm, chat, shop):
    details = ExchangeDetails(
        order_number="1001",
        item="",
        condition="good",
        opened="no",
        wanted="size large",
        reason="too small",
    )
    llm = use_llm(FakeLLM(route=Route.EXCHANGE, details=details, texts=("Swap accepted.",)))
    chat_id, send = await chat(MAYA)
    assert await send("Swap the shirt for a large") == ACKNOWLEDGEMENT + "Swap accepted."
    assert "The exchange was accepted: the Cotton T-shirt for size large" in llm.prompts[-1]
    assert "Cotton T-shirt exchange accepted" in llm.prompts[-1]  # the orders show it too
    assert shop == {}
    conversation, _ = await saved(chat_id)
    assert conversation.route is Route.EXCHANGE


async def test_order_status_gives_the_live_status(use_llm, chat, shop):
    llm = use_llm(FakeLLM(route=Route.ORDER_STATUS, texts=("On its way.",)))
    _, send = await chat(MAYA)
    assert await send("Where is my order 1004?") == ACKNOWLEDGEMENT + "On its way."
    assert "order 1004 (Running shoes): in transit" in llm.prompts[-1]


async def test_the_reply_after_a_managers_yes_sees_the_paid_refund(api, login, use_llm, chat, shop):
    details = ReturnDetails(item="", order_number="1002", condition="good", reason="not for me")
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
    details = ReturnDetails(item="", order_number="1002", condition="good", reason="not for me")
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
    orders = (await api.get("/orders", headers=maya)).json()
    [headphones] = next(o["items"] for o in orders if o["number"] == "1002")
    assert headphones["return_status"] == ("refunded" if decision == "approved" else "rejected")
    # Nobody else can read the chat.
    url = f"/conversations/{chat_id}/messages"
    assert (await api.get(url, headers=maya)).json() == latest["messages"]
    assert (await api.get(url, headers=dana)).status_code == 404


async def test_a_customer_sees_only_their_own_chats_newest_first(api, login, use_llm, chat):
    use_llm(FakeLLM())
    first, send_first = await chat(MAYA)
    second, send_second = await chat(MAYA)
    empty, _ = await chat(MAYA)
    pine, send_pine = await chat(PINE_MAYA)
    await send_first("How long do I have? " + "x" * 100)
    await send_second("Are shoes included?")
    await send_pine("Is the jacket waterproof?")

    async def listed(user_id):
        return (await api.get("/conversations", headers=await login(user_id))).json()

    chats = await listed(MAYA)
    assert [c["id"] for c in chats[:2]] == [second, first]
    assert chats[0]["title"] == "Are shoes included?" and chats[0]["status"] == "active"
    assert len(chats[1]["title"]) == 80
    assert not {empty, pine} & {c["id"] for c in chats}
    assert pine in {c["id"] for c in await listed(PINE_MAYA)}
    assert not {first, second} & {c["id"] for c in await listed(DANA)}

    # A new message moves an old chat to the top, and its title stays the same.
    use_llm(FakeLLM(route=Route.HUMAN))
    await send_first("Let me talk to a person")
    top = (await listed(MAYA))[0]
    assert (top["id"], top["status"]) == (first, "waiting_for_human")
    assert top["title"].startswith("How long do I have?")


async def test_a_failed_refund_goes_to_a_person(use_llm, chat, shop, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("the payment service is down")

    monkeypatch.setattr(payments, "refund", broken)
    details = ReturnDetails(item="", order_number="1001", condition="good", reason="too small")
    use_llm(FakeLLM(route=Route.RETURN, details=details))
    _, send = await chat(MAYA)
    assert await send("Return order 1001, it is unworn") == ACKNOWLEDGEMENT + HANDOVER


async def traces(chat_id):
    async with AdminSession() as session:
        found = await session.scalars(
            select(ReplyTrace)
            .where(ReplyTrace.conversation_id == chat_id)
            .order_by(ReplyTrace.created_at)
        )
        return found.all()


async def test_each_reply_leaves_a_trace(use_llm, chat, shop):
    details = ReturnDetails(item="", order_number="1001", condition="good", reason="too small")
    llm = use_llm(FakeLLM(route=Route.RETURN, details=details))
    chat_id, send = await chat(MAYA)
    await send("Return order 1001, it is unworn")
    llm.route = Route.QUESTION
    await send("Thanks!")

    first, second = await traces(chat_id)
    assert (first.route, first.model, first.error) == (Route.RETURN, "fake-model", None)
    # Router, planner and answer. The second reply starts counting again and has no planner.
    assert (first.model_calls, first.input_tokens, first.output_tokens) == (3, 400, 30)
    assert (second.model_calls, second.input_tokens, second.output_tokens) == (2, 300, 25)
    assert 0 <= first.first_text_ms <= first.answer_ms <= first.total_ms

    async with store_session(first.store_id + 1) as session:
        of_this_chat = select(ReplyTrace).where(ReplyTrace.conversation_id == chat_id)
        assert (await session.scalars(of_this_chat)).all() == []


@pytest.mark.parametrize(
    ("error", "saved_error"),
    [
        (LLMError("model is down"), "LLMError: model is down"),
        (TypeError("maya@example.com"), "TypeError"),  # may hold customer data
        (None, "The model gave an empty reply"),
    ],
)
async def test_a_trace_says_what_broke(use_llm, chat, error, saved_error):
    use_llm(FakeLLM(texts=(), error=error))
    chat_id, send = await chat(MAYA)
    await send("Where is my order?")
    [trace] = await traces(chat_id)
    assert trace.error == saved_error
    assert trace.route is Route.QUESTION  # what the router chose, before it broke


async def test_customers_see_only_their_own_traces(api, login, use_llm, chat, shop):
    details = ReturnDetails(item="", order_number="1002", condition="good", reason="not for me")
    llm = use_llm(FakeLLM(route=Route.RETURN, details=details))
    chat_id, send = await chat(MAYA)
    await send("Return the headphones, they are unused")
    llm.route, llm.error = Route.QUESTION, LLMError("secret detail")
    await send("How long do I have?")

    async def listed(user_id):
        response = await api.get("/traces", headers=await login(user_id))
        assert "secret detail" not in response.text
        return [t for t in response.json() if t["conversation_id"] == chat_id]

    question, returned = await listed(MAYA)
    assert (question["question"], question["failed"]) == ("How long do I have?", True)
    assert question["return_request"] is None
    assert (returned["question"], returned["failed"], returned["route"]) == (
        "Return the headphones, they are unused",
        False,
        "return",
    )
    assert returned["return_request"] == {
        "item_name": "Headphones",
        "refund_cents": 12000,
        "status": "pending_approval",
    }
    assert await listed(DANA) == [] and await listed(PINE_MAYA) == []
    assert (await api.get("/traces")).status_code == 401


async def test_asking_for_a_person_is_not_an_error(use_llm, chat):
    use_llm(FakeLLM(route=Route.HUMAN))
    chat_id, send = await chat(MAYA)
    await send("Let me talk to a person")
    await send("Hello?")  # not answered by the agent, so it has no trace
    [trace] = await traces(chat_id)
    assert (trace.route, trace.error, trace.model_calls) == (Route.HUMAN, None, 1)


async def test_a_lost_trace_does_not_lose_the_reply(use_llm, chat, monkeypatch):
    # Too long for its column, so the database refuses the trace.
    llm = use_llm(FakeLLM())
    monkeypatch.setattr(llm, "model", "x" * 101)
    chat_id, send = await chat(MAYA)
    assert await send("How long do I have?") == ACKNOWLEDGEMENT + "You have 30 days."
    _, messages = await saved(chat_id)
    assert messages[-1] == (Sender.AGENT, "You have 30 days.")
    assert await traces(chat_id) == []


async def test_a_question_the_policy_does_not_answer_goes_to_a_person(use_llm, chat):
    app.dependency_overrides[get_reranker] = UnsureReranker
    llm = use_llm(FakeLLM())
    chat_id, send = await chat(MAYA)
    assert await send("Do you sell bicycles?") == ACKNOWLEDGEMENT + NOT_IN_POLICY

    assert len(llm.prompts) == 1  # only the router: the model never wrote a reply
    conversation, _ = await saved(chat_id)
    assert conversation.status is ConversationStatus.WAITING_FOR_HUMAN
    [trace] = await traces(chat_id)
    assert (trace.route, trace.error) == (Route.QUESTION, None)


async def test_a_weak_passage_does_not_stop_a_return(use_llm, chat, shop):
    app.dependency_overrides[get_reranker] = UnsureReranker
    details = ReturnDetails(item="", order_number="1001", condition="good", reason="too small")
    use_llm(FakeLLM(route=Route.RETURN, details=details, texts=("All done.",)))
    _, send = await chat(MAYA)
    assert await send("Return order 1001, it is unworn") == ACKNOWLEDGEMENT + "All done."
    assert len(shop) == 1


@pytest.mark.parametrize(
    ("route", "score", "answers"),
    [
        (Route.QUESTION, MIN_SCORE, True),
        (Route.QUESTION, MIN_SCORE - 0.01, False),
        (Route.QUESTION, None, True),  # no reranker, so nothing to judge by
        (Route.RETURN, MIN_SCORE - 5, True),
        (Route.ORDER_STATUS, MIN_SCORE - 5, True),
    ],
)
def test_only_weak_policy_questions_are_held_back(route, score, answers):
    assert policy_answers(route, score) is answers


async def test_a_reply_that_claims_a_refund_that_did_not_happen_is_not_sent(use_llm, chat, shop):
    details = ReturnDetails(item="", order_number="1002", condition="good", reason="not for me")
    lie = ("Done! Your $120 ", "has been refunded.")
    use_llm(FakeLLM(route=Route.RETURN, details=details, texts=lie))
    chat_id, send = await chat(MAYA)
    assert await send("Return the headphones, they are unused") == ACKNOWLEDGEMENT + HANDOVER

    assert len(shop) == 0  # the refund still waits for a manager
    conversation, messages = await saved(chat_id)
    assert conversation.status is ConversationStatus.WAITING_FOR_HUMAN
    assert messages[-1] == (Sender.AGENT, HANDOVER)
    [trace] = await traces(chat_id)
    assert (trace.route, trace.error) == (Route.RETURN, CLAIMED_REFUND)


async def test_an_honest_reply_about_a_waiting_refund_is_sent(use_llm, chat, shop):
    details = ReturnDetails(item="", order_number="1002", condition="good", reason="not for me")
    honest = "Your return is saved. The $120 refund is waiting for a manager, nothing paid yet."
    use_llm(FakeLLM(route=Route.RETURN, details=details, texts=(honest,)))
    chat_id, send = await chat(MAYA)
    assert await send("Return the headphones, they are unused") == ACKNOWLEDGEMENT + honest
    conversation, _ = await saved(chat_id)
    assert conversation.status is ConversationStatus.ACTIVE
