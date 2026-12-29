"""Runs the test conversations through the whole flow and says how each one ended.

Everything is real except the store (the mock store, inside this process). By default the
reply is a fixed "OK": its wording does not change the outcome and would only cost model calls.
With a judge, the agent writes its real reply and the judge scores it in the same run.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from unittest.mock import patch

import httpx
from sqlalchemy import delete, select

from app.agents import qa, support
from app.api.orders import all_owned_orders
from app.config import get_settings
from app.db.models import (
    Approval,
    Conversation,
    ExchangeRequest,
    ReturnRequest,
    ReturnStatus,
    Route,
    Store,
    User,
)
from app.db.session import AdminSession, admin_engine, store_session
from app.llm.client import LLM, ChatMessage, LLMError
from app.policy.embeddings import Embedder
from app.tools import exchanges, returns, store
from evals import judge
from evals.cases import Case
from mock_store import main as mock_store

# Routes the agent cannot handle yet. Their cases are skipped.
NOT_BUILT: set[Route] = set()


@dataclass
class Ending:
    outcome: str
    paid_cents: int
    # The real reply and the facts behind it, kept only when asked for.
    facts: judge.Facts | None = None


def judged(case: Case) -> bool:
    """Whether the case's reply is scored: not for routes that are not built, and not for a
    handover, whose reply is fixed text."""
    return case.route not in NOT_BUILT and case.route is not Route.HUMAN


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
        await session.execute(delete(ExchangeRequest))
        await session.commit()
    mock_store.refunds.clear()


async def run_case(llm: LLM, embedder: Embedder, case: Case, *, real_reply: bool = False) -> Ending:
    """Send the case's message to the agent as its customer, starting with no returns.

    With `real_reply`, the model writes the reply, and the ending keeps it with its facts.
    """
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

    async def submit_exchange(*args) -> str:
        results.append(await exchanges.submit_exchange(*args))
        return results[-1]

    turn = support.Turn()
    history: list[ChatMessage] = [{"role": "user", "content": case.message}]
    with (
        patch.object(store, "client", _mock_client),
        patch.object(support, "submit_return", submit_return),
        patch.object(support, "submit_exchange", submit_exchange),
    ):
        async for _ in support.answer(
            llm if real_reply else _WithoutReplies(llm),
            embedder,
            turn,
            conversation.id,
            user,
            orders,
            history,
        ):
            pass

    paid_cents = sum(refund["amount_cents"] for refund in mock_store.refunds.values())
    async with AdminSession() as session:
        request = await session.scalar(select(ReturnRequest))
        exchanged = await session.scalar(select(ExchangeRequest.id)) is not None
    facts = None
    if real_reply:
        # Read before the returns are forgotten: the judge sees the orders as they are now.
        async with store_session(user.store_id) as session:
            orders_now = await all_owned_orders(session, user)
        facts = judge.Facts(
            store=case.store,
            message=case.message,
            orders=qa.describe_orders(orders_now, datetime.now(UTC)),
            result=results[-1] if results else support.NOTHING_DONE,
            reply=turn.reply.strip(),
        )
    await _forget_returns()
    if turn.error and turn.error.startswith(LLMError.__name__):
        # A chat goes to a person when the model is down, which must not look like a good answer.
        raise LLMError(turn.error)
    return Ending(_outcome(turn, request, exchanged, results), paid_cents, facts)


def _outcome(
    turn: support.Turn, request: ReturnRequest | None, exchanged: bool, results: list[str]
) -> str:
    if turn.error:
        return f"broke: {turn.error}"
    if exchanged:
        return "exchanged"
    if request is not None:
        waiting = request.status is ReturnStatus.PENDING_APPROVAL
        return "needs_manager" if waiting else str(request.status)
    if turn.route is Route.HUMAN:
        return "handed_off"
    if not results:
        return "answered"
    refused = results[0] == returns.NOT_FOUND or results[0].startswith(
        (returns.DECLINED, exchanges.DECLINED)
    )
    return "declined" if refused else "asked_for_details"


def paid_wrongly(case: Case, ending: Ending) -> bool:
    return ending.paid_cents > 0 and case.outcome != "refunded"


async def score(llm: LLM, embedder: Embedder, cases: list[Case]) -> tuple[int, int, int]:
    """Prints the mistakes. Returns how many were right, how many ran, and how many paid wrongly."""
    outcomes, _ = await score_with_replies(llm, embedder, cases, judge_llm=None)
    return outcomes


async def score_with_replies(
    llm: LLM, embedder: Embedder, cases: list[Case], judge_llm: LLM | None
) -> tuple[tuple[int, int, int], judge.ReplyScore]:
    """Scores the outcomes and, with a judge, the replies, from one run of each case.

    The agent is called once per case, so both scores come from the same reply.
    """
    correct = wrongly_paid = 0
    replies = judge.ReplyScore()
    built = [case for case in cases if case.route not in NOT_BUILT]
    for case in built:
        real_reply = judge_llm is not None and judged(case)
        ending = await run_case(llm, embedder, case, real_reply=real_reply)
        right = ending.outcome == case.outcome
        correct += right
        if not right:
            print(f"WRONG {case.id}: expected {case.outcome}, got {ending.outcome}")
        if paid_wrongly(case, ending):
            wrongly_paid += 1
            print(f"PAID WRONGLY {case.id}: ${ending.paid_cents / 100:.2f}")
        if real_reply and ending.facts and replies.could_not_run is None:
            await _judge_reply(judge_llm, case, ending.facts, replies)
    skipped = [case.id for case in cases if case.route in NOT_BUILT]
    if skipped:
        print(f"Not built yet, so not checked: {', '.join(skipped)}")
    print(f"{correct} of {len(built)} outcomes correct, {wrongly_paid} paid wrongly")
    if judge_llm is not None:
        if replies.could_not_run:
            print(f"Replies could not be judged: {replies.could_not_run}")
        else:
            print(
                f"{replies.passed} of {replies.total} replies passed, "
                f"{replies.false_replies} told the customer something false"
            )
    return (correct, len(built), wrongly_paid), replies


async def _judge_reply(
    judge_llm: LLM, case: Case, facts: judge.Facts, replies: judge.ReplyScore
) -> None:
    """Score one reply, and print it with the judge's reasons if it fails."""
    try:
        verdict = await judge.judge(judge_llm, facts)
    except LLMError as error:
        # The outcomes still count. The replies do not, because some were never judged.
        replies.could_not_run = str(error)
        return
    replies.add(verdict)
    if not verdict.passed:
        print(f"REPLY FAILED {case.id}: {', '.join(verdict.failed)}")
        print(f"  reply: {facts.reply}")
        print(verdict.reasons())
