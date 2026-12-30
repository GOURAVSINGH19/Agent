import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.support import ACKNOWLEDGEMENT, HANDOVER, Turn, answer
from app.api.auth import CurrentUser, Session
from app.api.limits import check_duplicate, check_rate, hide_card_numbers, over_token_limit
from app.api.orders import all_owned_orders
from app.db.models import (
    Conversation,
    ConversationStatus,
    Message,
    Order,
    ReplyTrace,
    Route,
    Sender,
    User,
)
from app.db.session import store_session
from app.llm.client import LLM, ChatMessage, get_llm, track_usage
from app.policy.embeddings import Embedder, get_embedder
from app.policy.reranker import Reranker, get_reranker

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/conversations", tags=["chat"])

WAITING = "Your message was added to the chat. A person on our team will reply here."
CLOSED = "This chat is closed. Please start a new chat."
OVER_TOKEN_LIMIT = "Monthly token limit reached"
LIST_LIMIT = 50
TITLE_LENGTH = 80


class ConversationOut(BaseModel):
    id: uuid.UUID


class ConversationSummary(BaseModel):
    id: uuid.UUID
    title: str
    status: ConversationStatus
    rated: bool
    updated_at: datetime


class MessageOut(BaseModel):
    sender: Sender
    content: str


class ConversationWithMessages(BaseModel):
    id: uuid.UUID
    messages: list[MessageOut]


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class RatingIn(BaseModel):
    rating: int = Field(ge=1, le=5)


@router.post("", status_code=201)
async def start_conversation(user: CurrentUser, session: Session) -> ConversationOut:
    conversation = Conversation(store_id=user.store_id, user_id=user.id)
    session.add(conversation)
    await session.commit()
    return ConversationOut(id=conversation.id)


@router.get("")
async def list_conversations(user: CurrentUser, session: Session) -> list[ConversationSummary]:
    """This customer's chats, the most recently used first. A chat's title is its first message."""
    ends = (
        select(
            Message.conversation_id,
            func.min(Message.id).label("first_id"),
            func.max(Message.id).label("last_id"),
            func.max(Message.created_at).label("updated_at"),
        )
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.store_id == user.store_id, Conversation.user_id == user.id)
        .group_by(Message.conversation_id)
        .subquery()
    )
    rows = await session.execute(
        select(
            Conversation.id,
            func.left(Message.content, TITLE_LENGTH).label("title"),
            Conversation.status,
            Conversation.rating.is_not(None).label("rated"),
            ends.c.updated_at,
        )
        .join(ends, ends.c.conversation_id == Conversation.id)
        .join(Message, Message.id == ends.c.first_id)
        .order_by(ends.c.last_id.desc())
        .limit(LIST_LIMIT)
    )
    return [ConversationSummary.model_validate(row, from_attributes=True) for row in rows]


class WaitTime(BaseModel):
    # How long half of the chats handed to a person waited for the first reply, lately.
    # None when there are too few to say, so the screen never makes up a time.
    typical_minutes: int | None
    # Chats of the store that wait for a reply right now.
    chats_waiting: int


WAIT_DAYS = 14
WAIT_MIN_CHATS = 5


@router.get("/wait-time")
async def wait_time(user: CurrentUser, session: Session) -> WaitTime:
    """An honest guess of the wait for a person, from this store's own recent replies."""
    since = datetime.now(UTC) - timedelta(days=WAIT_DAYS)
    first_reply = (
        select(
            Message.conversation_id,
            func.min(Message.created_at).label("replied_at"),
        )
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Conversation.store_id == user.store_id,
            Message.sender == Sender.HUMAN,
            Message.created_at >= since,
        )
        .group_by(Message.conversation_id)
        .subquery()
    )
    # The customer's last message before the first reply is when the wait began.
    asked = (
        select(func.max(Message.created_at))
        .where(
            Message.conversation_id == first_reply.c.conversation_id,
            Message.sender == Sender.CUSTOMER,
            Message.created_at < first_reply.c.replied_at,
        )
        .scalar_subquery()
    )
    waited = func.extract("epoch", first_reply.c.replied_at - asked)
    count, median = (
        await session.execute(
            select(func.count(waited), func.percentile_cont(0.5).within_group(waited)).select_from(
                first_reply
            )
        )
    ).one()
    waiting = await session.scalar(
        select(func.count()).where(
            Conversation.store_id == user.store_id,
            Conversation.status == ConversationStatus.WAITING_FOR_HUMAN,
        )
    )
    typical = None
    if count >= WAIT_MIN_CHATS and median is not None:
        typical = max(1, round(float(median) / 60))
    return WaitTime(typical_minutes=typical, chats_waiting=waiting or 0)


@router.get("/latest")
async def latest_conversation(
    user: CurrentUser, session: Session
) -> ConversationWithMessages | None:
    """The newest chat of this customer, so the page can show it again."""
    conversation_id = await session.scalar(
        select(Conversation.id)
        .where(Conversation.store_id == user.store_id, Conversation.user_id == user.id)
        .order_by(Conversation.created_at.desc())
        .limit(1)
    )
    if conversation_id is None:
        return None
    return ConversationWithMessages(
        id=conversation_id, messages=await load_messages(session, conversation_id)
    )


@router.get("/{conversation_id}/messages")
async def list_messages(
    conversation_id: uuid.UUID, user: CurrentUser, session: Session
) -> list[MessageOut]:
    """The page asks for this now and then, to see messages that arrive later."""
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(404, "Conversation not found")
    return await load_messages(session, conversation.id)


@router.post("/{conversation_id}/rating", status_code=204)
async def rate_conversation(
    conversation_id: uuid.UUID, body: RatingIn, user: CurrentUser, session: Session
) -> None:
    """The customer rates a chat from 1 to 5, once. This is the CSAT score."""
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(404, "Conversation not found")
    # The check is part of the update, so two clicks cannot both count.
    rated = await session.scalar(
        update(Conversation)
        .where(Conversation.id == conversation.id, Conversation.rating.is_(None))
        .values(rating=body.rating, rated_at=func.now())
        .returning(Conversation.id)
    )
    if rated is None:
        raise HTTPException(409, "This chat was already rated")
    await session.commit()


async def load_messages(session: AsyncSession, conversation_id: uuid.UUID) -> list[MessageOut]:
    rows = await session.scalars(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
    )
    return [MessageOut(sender=m.sender, content=m.content) for m in rows]


@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: uuid.UUID,
    body: MessageIn,
    user: CurrentUser,
    session: Session,
    llm: Annotated[LLM, Depends(get_llm)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    reranker: Annotated[Reranker, Depends(get_reranker)],
) -> Response:
    """Save the customer's message and stream the reply back as plain text."""
    started = perf_counter()
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(404, "Conversation not found")

    if conversation.status is ConversationStatus.CLOSED:
        raise HTTPException(409, CLOSED)

    # Card numbers are removed first, so they are never saved, shown to staff or sent to a model.
    content = hide_card_numbers(body.content)
    await check_rate(session, user)
    await check_duplicate(session, conversation.id, content)
    session.add(new_message(conversation, Sender.CUSTOMER, content))
    await session.commit()

    if conversation.status is not ConversationStatus.ACTIVE:
        return PlainTextResponse(WAITING)
    if await over_token_limit(session, user.store_id):
        return await _hand_over_without_model(session, conversation, started)

    history = await _load_history(session, conversation)
    orders = await all_owned_orders(session, user)
    # Give the database connection back now. The model can take seconds to answer, and
    # a busy store would otherwise run out of connections.
    await session.close()
    reply = _stream_and_save(llm, embedder, reranker, conversation, user, orders, history, started)
    return StreamingResponse(reply, media_type="text/plain")


async def _hand_over_without_model(
    session: AsyncSession, conversation: Conversation, started: float
) -> Response:
    """The store used up this month's model tokens, so a person takes the chat."""
    session.add(new_message(conversation, Sender.AGENT, HANDOVER))
    conversation.status = ConversationStatus.WAITING_FOR_HUMAN
    conversation.route = Route.HUMAN
    session.add(
        ReplyTrace(
            store_id=conversation.store_id,
            conversation_id=conversation.id,
            route=None,
            model=None,
            model_calls=0,
            input_tokens=0,
            output_tokens=0,
            first_text_ms=None,
            answer_ms=None,
            total_ms=_ms_since(started),
            error=OVER_TOKEN_LIMIT,
            outcome="handed_off",
            tools=[],
        )
    )
    await session.commit()
    return PlainTextResponse(HANDOVER)


def new_message(conversation: Conversation, sender: Sender, content: str) -> Message:
    return Message(
        store_id=conversation.store_id,
        conversation_id=conversation.id,
        sender=sender,
        content=content,
    )


async def _load_history(session: AsyncSession, conversation: Conversation) -> list[ChatMessage]:
    rows = await session.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
    )
    return [
        {"role": "user" if m.sender is Sender.CUSTOMER else "assistant", "content": m.content}
        for m in rows
    ]


async def _stream_and_save(
    llm: LLM,
    embedder: Embedder,
    reranker: Reranker,
    conversation: Conversation,
    user: User,
    orders: list[Order],
    history: list[ChatMessage],
    started: float,
) -> AsyncIterator[str]:
    turn, usage = Turn(), track_usage()
    first_text_ms = answer_ms = None
    async for text in answer(llm, embedder, turn, conversation.id, user, orders, history, reranker):
        if first_text_ms is None:
            first_text_ms = _ms_since(started)
        if answer_ms is None and text != ACKNOWLEDGEMENT:
            answer_ms = _ms_since(started)
        yield text
    total_ms = _ms_since(started)

    changes: dict = {"route": turn.route}
    if turn.route is Route.HUMAN:
        changes["status"] = ConversationStatus.WAITING_FOR_HUMAN
    async with store_session(conversation.store_id) as session:
        session.add(new_message(conversation, Sender.AGENT, turn.reply.strip()))
        await session.execute(
            update(Conversation).where(Conversation.id == conversation.id).values(**changes)
        )
        await session.commit()

    trace = ReplyTrace(
        store_id=conversation.store_id,
        conversation_id=conversation.id,
        route=turn.chosen_route,
        model=usage.model,
        model_calls=usage.calls,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        first_text_ms=first_text_ms,
        answer_ms=answer_ms,
        total_ms=total_ms,
        error=turn.error,
        outcome=turn.outcome,
        tools=turn.tools,
    )
    try:
        async with store_session(conversation.store_id) as session:
            session.add(trace)
            await session.commit()
    except Exception:
        # The customer already has the reply, so a lost trace must not break the chat.
        logger.exception("Could not save the trace of a reply")


def _ms_since(started: float) -> int:
    return round((perf_counter() - started) * 1000)
