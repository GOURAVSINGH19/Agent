"""Answers one customer message: router, then policy search, then the Q&A agent or a person."""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime

from app.agents import qa
from app.agents.router import choose_route
from app.db.models import Order, Route, User
from app.llm.client import LLM, ChatMessage
from app.policy.embeddings import Embedder
from app.policy.retrieval import search_policy, search_text

logger = logging.getLogger(__name__)

ACKNOWLEDGEMENT = "Let me check that for you.\n\n"
HANDOVER = "I'm passing this chat to a person on our team. They will reply here."


@dataclass
class Turn:
    """What happened while answering one message. Filled in as the answer streams."""

    route: Route | None = None
    reply: str = ""


async def answer(
    llm: LLM,
    embedder: Embedder,
    turn: Turn,
    user: User,
    orders: list[Order],
    history: list[ChatMessage],
) -> AsyncIterator[str]:
    yield ACKNOWLEDGEMENT
    try:
        turn.route = await choose_route(llm, history)
        if turn.route is not Route.HUMAN:
            passages = await search_policy(embedder, user.store_id, search_text(history))
            prompt = qa.build_prompt(user.store.name, passages, orders, datetime.now(UTC))
            async for text in qa.reply(llm, prompt, history):
                turn.reply += text
                yield text
    except Exception:
        # Whatever broke, the customer must not be left with a dead chat.
        logger.exception("Could not answer, so passing the chat to a person")
        turn.route = Route.HUMAN

    if turn.route is Route.HUMAN or not turn.reply.strip():
        turn.route = Route.HUMAN
        text = f"\n\n{HANDOVER}" if turn.reply else HANDOVER
        turn.reply += text
        yield text
