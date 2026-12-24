"""Answers one customer message: router first, then the Q&A agent or a person."""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.agents import qa
from app.agents.router import choose_route
from app.db.models import Route
from app.llm.client import LLM, ChatMessage

logger = logging.getLogger(__name__)

ACKNOWLEDGEMENT = "Let me check that for you.\n\n"
HANDOVER = "I'm passing this chat to a person on our team. They will reply here."


@dataclass
class Turn:
    """What happened while answering one message. Filled in as the answer streams."""

    route: Route | None = None
    reply: str = ""


async def answer(
    llm: LLM, turn: Turn, prompt: str, history: list[ChatMessage]
) -> AsyncIterator[str]:
    yield ACKNOWLEDGEMENT
    try:
        turn.route = await choose_route(llm, history)
        if turn.route is not Route.HUMAN:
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
