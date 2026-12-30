"""Answers one customer message: router, a planner or lookup for the route, policy search,
then the Q&A agent."""

import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.agents import qa
from app.agents.exchange_planner import plan_exchange
from app.agents.reply_check import check_reply
from app.agents.return_planner import plan_return
from app.agents.router import choose_route
from app.api.orders import all_owned_orders
from app.db.models import Order, Route, User
from app.db.session import store_session
from app.llm.client import LLM, ChatMessage, LLMError
from app.policy.embeddings import Embedder
from app.policy.reranker import MIN_SCORE, Reranker
from app.policy.retrieval import find_policy, search_text
from app.tools.exchanges import submit_exchange
from app.tools.order_status import look_up_status
from app.tools.returns import submit_return

logger = logging.getLogger(__name__)

ACKNOWLEDGEMENT = "Let me check that for you.\n\n"
NOTHING_DONE = "Nothing was done for this message."
HANDOVER = "I'm passing this chat to a person on our team. They will reply here."
NOT_IN_POLICY = (
    "I'm not sure our policy covers that, so I'm passing this chat to a person on our team. "
    "They will reply here."
)


@dataclass
class Turn:
    """What happened while answering one message. Filled in as the answer streams."""

    route: Route | None = None
    reply: str = ""
    # The router's own choice. `route` changes to HUMAN when something breaks.
    chosen_route: Route | None = None
    error: str | None = None
    # A question that the policy does not seem to answer, so a person takes it.
    not_in_policy: bool = False
    # What the system did for the message, for the Q&A agent, and the steps that ran.
    result: str | None = None
    tools: list[str] = field(default_factory=list)

    @property
    def outcome(self) -> str:
        """One word for how the message ended, for traces and the manager's numbers."""
        if self.error and self.route is Route.HUMAN:
            return "failed"
        if self.not_in_policy or self.route is Route.HUMAN:
            return "handed_off"
        return outcome_of(self.result or NOTHING_DONE)


def outcome_of(result: str) -> str:
    """Read the outcome from what the tools reported. The texts come from app/tools."""
    checks = [
        ("was refunded", "refunded"),
        ("waiting for a manager", "needs_manager"),
        ("is approved, but not paid", "approved_unpaid"),
        ("rejected the refund", "rejected"),
        ("exchange was accepted", "exchanged"),
        ("was declined", "declined"),
        ("not on the customer's account", "not_found"),
        ("carrier's live status", "status_given"),
        ("has not shipped yet", "status_given"),
        ("delivery service did not answer", "carrier_down"),
        ("Nothing was done yet", "asked_for_details"),
        ("Ask which order", "asked_for_details"),
        ("already being", "not_possible"),
    ]
    for words, outcome in checks:
        if words in result:
            return outcome
    return "answered"


def policy_answers(route: Route, top_score: float | None) -> bool:
    """False for a policy question whose best passage scores too low to trust.

    Only questions are judged: a return or an order answer rests on the order and the
    rules, not on the policy text, so a weak passage does not make it wrong.
    """
    return route is not Route.QUESTION or top_score is None or top_score >= MIN_SCORE


def describe_error(error: Exception) -> str:
    """Safe to save: other libraries can put customer data in their messages, so those are cut."""
    name = type(error).__name__
    return f"{name}: {error}" if isinstance(error, LLMError) else name


async def answer(
    llm: LLM,
    embedder: Embedder,
    turn: Turn,
    conversation_id: uuid.UUID,
    user: User,
    orders: list[Order],
    history: list[ChatMessage],
    reranker: Reranker | None = None,
) -> AsyncIterator[str]:
    yield ACKNOWLEDGEMENT
    try:
        turn.tools.append("router")
        turn.route = turn.chosen_route = await choose_route(llm, history)
        if turn.route is not Route.HUMAN:
            now, result = datetime.now(UTC), NOTHING_DONE
            if turn.route in (Route.RETURN, Route.EXCHANGE):
                if turn.route is Route.RETURN:
                    turn.tools.append("return_planner")
                    details = await plan_return(llm, orders, history)
                    turn.tools.append("submit_return")
                    result = await submit_return(user, conversation_id, details, now)
                else:
                    turn.tools.append("exchange_planner")
                    wanted = await plan_exchange(llm, orders, history)
                    turn.tools.append("submit_exchange")
                    result = await submit_exchange(user, conversation_id, wanted, now)
                # Load the orders again, because the request may have changed them.
                async with store_session(user.store_id) as session:
                    orders = await all_owned_orders(session, user)
            elif turn.route is Route.ORDER_STATUS:
                turn.tools.append("order_status")
                result = await look_up_status(user, orders, history)
            turn.result = result
            turn.tools.append("policy_search")
            found = await find_policy(
                embedder, user.store_id, search_text(history), reranker=reranker
            )
            if policy_answers(turn.route, found.top_score):
                prompt = qa.build_prompt(user.store.name, found.passages, orders, result, now)
                # The whole reply is checked before the customer sees any of it. It is one
                # to three sentences, and the acknowledgement already went out, so waiting
                # for it costs little.
                turn.tools.append("qa")
                reply = "".join([text async for text in qa.reply(llm, prompt, history)])
                turn.error = check_reply(reply, turn.route, result, orders)
                if turn.error:
                    turn.route = Route.HUMAN
                else:
                    turn.reply = reply
                    if reply:
                        yield reply
            else:
                # Not an error: `chosen_route` stays QUESTION, so traces still show these.
                turn.route, turn.not_in_policy = Route.HUMAN, True
        if turn.route is not Route.HUMAN and not turn.reply.strip():
            turn.error = "The model gave an empty reply"
    except Exception as error:
        # Whatever broke, the customer must not be left with a dead chat.
        logger.exception("Could not answer, so passing the chat to a person")
        turn.error = describe_error(error)
        turn.route = Route.HUMAN

    if turn.route is Route.HUMAN or not turn.reply.strip():
        turn.route = Route.HUMAN
        handover = NOT_IN_POLICY if turn.not_in_policy else HANDOVER
        text = f"\n\n{handover}" if turn.reply else handover
        turn.reply += text
        yield text
