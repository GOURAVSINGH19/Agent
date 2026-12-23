import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents import qa
from app.api.auth import CurrentUser, Session
from app.db.models import Conversation, Message, Sender
from app.db.session import SessionLocal
from app.llm.client import ChatMessage

router = APIRouter(prefix="/conversations", tags=["chat"])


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
    conversation_id: uuid.UUID, body: MessageIn, user: CurrentUser, session: Session
) -> StreamingResponse:
    """Save the customer's message and stream the reply back as plain text."""
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(404, "Conversation not found")

    session.add(
        Message(
            store_id=conversation.store_id,
            conversation_id=conversation.id,
            sender=Sender.CUSTOMER,
            content=body.content,
        )
    )
    await session.commit()

    rows = await session.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
    )
    history: list[ChatMessage] = [
        {"role": "user" if m.sender == Sender.CUSTOMER else "assistant", "content": m.content}
        for m in rows
    ]
    return StreamingResponse(_stream_and_save(conversation, history), media_type="text/plain")


async def _stream_and_save(
    conversation: Conversation, history: list[ChatMessage]
) -> AsyncIterator[str]:
    parts: list[str] = []
    async for text in qa.reply(history):
        parts.append(text)
        yield text
    # The request's own session is closed once streaming starts, so open a new one.
    async with SessionLocal() as session:
        session.add(
            Message(
                store_id=conversation.store_id,
                conversation_id=conversation.id,
                sender=Sender.AGENT,
                content="".join(parts).strip(),
            )
        )
        await session.commit()
