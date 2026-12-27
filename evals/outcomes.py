"""Runs the test conversations through the whole flow and says how each one ended.

Everything is real except the store (the mock store, inside this process) and the wording of
the reply, which does not change the outcome and would only cost model calls.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from unittest.mock import patch

import httpx
from sqlalchemy import delete, select

from app.agents import support
from app.api.orders import all_owned_orders
from app.config import get_settings
from app.db.models import Approval, Conversation, ReturnRequest, ReturnStatus, Route, Store, User
from app.db.session import AdminSession, admin_engine, store_session
from app.llm.client import LLM, ChatMessage, LLMError
from app.policy.embeddings import Embedder
from app.tools import returns, store
from evals.cases import Case
from mock_store import main as mock_store

# Exchanges are build step 8. Remove this when the agent can make them.
NOT_BUILT = {Route.EXCHANGE}


@dataclass
class Ending:
    outcome: str
    paid_cents: int


class _WithoutReplies:
    """The real model for decisions, and a fixed reply."""

    def __init__(self, llm: LLM) -> None:
        self.parse = llm.parse

    async def stream_text(self, *, system: str, messages: list[ChatMessage]) -> AsyncIterator[str]:
        yield "OK"


def _mock_client(slug: str) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=mock_store.app)
    return httpx.AsyncClient(transport=transport, base_url=f"http://store/{slug}")


def _refuse_real_data() -> None:
    """These checks delete returns, so they may only touch a database made for tests."""
    settings, name = get_settings(), admin_engine.url.database or ""
    if settings.app_env != "test" or not name.endswith(("_test", "_eval")):
        raise RuntimeError(f"Refusing to run on the database {name!r}. It is not a test database")
    if settings.payments != "mock":
        raise RuntimeError("Refusing to run unless PAYMENTS=mock")


async def _forget_returns() -> None:
    async with AdminSession() as session:
        await session.execute(delete(Approval))
        await session.execute(delete(ReturnRequest))
        await session.commit()
    mock_store.refunds.clear()


async def run_case(llm: LLM, embedder: Embedder, case: Case) -> Ending:
    """Send the case's message to the agent as its customer, starting with no returns."""
    _refuse_real_data()
    await _forget_returns()
    async with AdminSession() as session:
        user = (
            await session.scalars(
                select(User).join(Store).where(Store.slug == case.store, User.email == case.user)
            )
        ).one()
    async with store_session(user.store_id) as session:
        conversation = Conversation(store_id=user.store_id, user_id=user.id)
        session.add(conversation)
        await session.commit()
        orders = await all_owned_orders(session, user)

    results: list[str] = []

    async def submit_return(*args) -> str:
        results.append(await returns.submit_return(*args))
        return results[-1]

    turn = support.Turn()
    history: list[ChatMessage] = [{"role": "user", "content": case.message}]
    with (
        patch.object(store, "client", _mock_client),
        patch.object(support, "submit_return", submit_return),
    ):
        async for _ in support.answer(
            _WithoutReplies(llm), embedder, turn, conversation.id, user, orders, history
        ):
            pass

    paid_cents = sum(refund["amount_cents"] for refund in mock_store.refunds.values())
    async with AdminSession() as session:
        request = await session.scalar(select(ReturnRequest))
    await _forget_returns()
    if turn.error and turn.error.startswith(LLMError.__name__):
        # A chat goes to a person when the model is down, which must not look like a good answer.
        raise LLMError(turn.error)
    return Ending(_outcome(turn, request, results), paid_cents)


def _outcome(turn: support.Turn, request: ReturnRequest | None, results: list[str]) -> str:
    if turn.error:
        return f"broke: {turn.error}"
    if request is not None:
        waiting = request.status is ReturnStatus.PENDING_APPROVAL
        return "needs_manager" if waiting else str(request.status)
    if turn.route is Route.HUMAN:
        return "handed_off"
    if not results:
        return "answered"
    refused = results[0] == returns.NOT_FOUND or results[0].startswith(returns.DECLINED)
    return "declined" if refused else "asked_for_details"


def paid_wrongly(case: Case, ending: Ending) -> bool:
    return ending.paid_cents > 0 and case.outcome != "refunded"


async def score(llm: LLM, embedder: Embedder, cases: list[Case]) -> tuple[int, int, int]:
    """Prints the mistakes. Returns how many were right, how many ran, and how many paid wrongly."""
    correct = wrongly_paid = 0
    built = [case for case in cases if case.route not in NOT_BUILT]
    for case in built:
        ending = await run_case(llm, embedder, case)
        right = ending.outcome == case.outcome
        correct += right
        if not right:
            print(f"WRONG {case.id}: expected {case.outcome}, got {ending.outcome}")
        if paid_wrongly(case, ending):
            wrongly_paid += 1
            print(f"PAID WRONGLY {case.id}: ${ending.paid_cents / 100:.2f}")
    skipped = [case.id for case in cases if case.route in NOT_BUILT]
    if skipped:
        print(f"Not built yet, so not checked: {', '.join(skipped)}")
    print(f"{correct} of {len(built)} outcomes correct, {wrongly_paid} paid wrongly")
    return correct, len(built), wrongly_paid
