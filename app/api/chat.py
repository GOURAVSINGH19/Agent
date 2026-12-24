import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import qa
from app.agents.support import Turn, answer
from app.api.auth import CurrentUser, Session
from app.api.orders import all_owned_orders
from app.db.models import Conversation, ConversationStatus, Message, Route, Sender
from app.db.session import SessionLocal
from app.llm.client import LLM, ChatMessage, get_llm
from app.policy.retrieval import load_policy

router = APIRouter(prefix="/conversations", tags=["chat"])

WAITING = "Your message was added to the chat. A person on our team will reply here."


class ConversationOut(BaseModel):
    id: uuid.UUID


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


@router.post("", status_code=201)
async def start_conversation(user: CurrentUser, session: Session) -> ConversationOut:
    conversation = Conversation(store_id=user.store_id, user_id=user.id)
    session.add(conversation)
    await session.commit()
    return ConversationOut(id=conversation.id)


@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: uuid.UUID,
    body: MessageIn,
    user: CurrentUser,
    session: Session,
    llm: Annotated[LLM, Depends(get_llm)],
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
    prompt = qa.build_prompt(
        user.store.name, load_policy(user.store.slug), orders, datetime.now(UTC)
    )
    # Give the database connection back now. The model can take seconds to answer, and
    # a busy store would otherwise run out of connections.
    await session.close()
    return StreamingResponse(
        _stream_and_save(llm, conversation, prompt, history), media_type="text/plain"
    )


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
    llm: LLM, conversation: Conversation, prompt: str, history: list[ChatMessage]
) -> AsyncIterator[str]:
    turn = Turn()
    async for text in answer(llm, turn, prompt, history):
        yield text

    changes: dict = {"route": turn.route}
    if turn.route is Route.HUMAN:
        changes["status"] = ConversationStatus.WAITING_FOR_HUMAN
    async with SessionLocal() as session:
        session.add(_message(conversation, Sender.AGENT, turn.reply.strip()))
        await session.execute(
            update(Conversation).where(Conversation.id == conversation.id).values(**changes)
        )
        await session.commit()
