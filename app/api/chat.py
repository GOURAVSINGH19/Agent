import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.support import Turn, answer
from app.api.auth import CurrentUser, Session
from app.api.orders import all_owned_orders
from app.db.models import Conversation, ConversationStatus, Message, Order, Route, Sender, User
from app.db.session import store_session
from app.llm.client import LLM, ChatMessage, get_llm
from app.policy.embeddings import Embedder, get_embedder

router = APIRouter(prefix="/conversations", tags=["chat"])

WAITING = "Your message was added to the chat. A person on our team will reply here."


class ConversationOut(BaseModel):
    id: uuid.UUID


class MessageOut(BaseModel):
    sender: Sender
    content: str


class ConversationWithMessages(BaseModel):
    id: uuid.UUID
    messages: list[MessageOut]


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


@router.post("", status_code=201)
async def start_conversation(user: CurrentUser, session: Session) -> ConversationOut:
    conversation = Conversation(store_id=user.store_id, user_id=user.id)
    session.add(conversation)
    await session.commit()
    return ConversationOut(id=conversation.id)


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
        id=conversation_id, messages=await _messages(session, conversation_id)
    )


@router.get("/{conversation_id}/messages")
async def list_messages(
    conversation_id: uuid.UUID, user: CurrentUser, session: Session
) -> list[MessageOut]:
    """The page asks for this every few seconds, to see messages that arrive later."""
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(404, "Conversation not found")
    return await _messages(session, conversation.id)


async def _messages(session: AsyncSession, conversation_id: uuid.UUID) -> list[MessageOut]:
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
) -> Response:
    """Save the customer's message and stream the reply back as plain text."""
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(404, "Conversation not found")

    session.add(_message(conversation, Sender.CUSTOMER, body.content))
    await session.commit()

    if conversation.status is not ConversationStatus.ACTIVE:
        return PlainTextResponse(WAITING)

    history = await _load_history(session, conversation)
    orders = await all_owned_orders(session, user)
    # Give the database connection back now. The model can take seconds to answer, and
    # a busy store would otherwise run out of connections.
    await session.close()
    reply = _stream_and_save(llm, embedder, conversation, user, orders, history)
    return StreamingResponse(reply, media_type="text/plain")


def _message(conversation: Conversation, sender: Sender, content: str) -> Message:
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
    conversation: Conversation,
    user: User,
    orders: list[Order],
    history: list[ChatMessage],
) -> AsyncIterator[str]:
    turn = Turn()
    async for text in answer(llm, embedder, turn, conversation.id, user, orders, history):
        yield text

    changes: dict = {"route": turn.route}
    if turn.route is Route.HUMAN:
        changes["status"] = ConversationStatus.WAITING_FOR_HUMAN
    async with store_session(conversation.store_id) as session:
        session.add(_message(conversation, Sender.AGENT, turn.reply.strip()))
        await session.execute(
            update(Conversation).where(Conversation.id == conversation.id).values(**changes)
        )
        await session.commit()
