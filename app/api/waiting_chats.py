"""Managers read and answer the chats of their own store that are waiting for a person.

A chat stays here after a reply until a manager closes it or gives it back to the agent.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import case, func, select, update

from app.api.auth import CurrentManager, Session
from app.api.chat import MessageOut, load_messages, new_message
from app.db.models import Conversation, ConversationStatus, Message, Sender, User

router = APIRouter(prefix="/waiting-chats", tags=["waiting chats"])

LIST_LIMIT = 100
CLOSED_NOTE = (
    "Our team closed this chat. If you need anything else, start a new chat. "
    "We would love to know how we did."
)
HANDED_BACK_NOTE = "The AI assistant will answer your next message here again."
PREVIEW_LENGTH = 200


class WaitingChat(BaseModel):
    id: uuid.UUID
    customer_name: str
    # The customer's latest message.
    preview: str
    # The customer wrote something that no person has answered yet.
    needs_reply: bool
    updated_at: datetime


class ReplyIn(BaseModel):
    content: Annotated[str, StringConstraints(strip_whitespace=True)] = Field(
        min_length=1, max_length=4000
    )


async def waiting_chat(
    conversation_id: uuid.UUID, manager: CurrentManager, session: Session
) -> Conversation:
    """A chat that this manager may open: in their store, and waiting for a person."""
    conversation = await session.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.store_id == manager.store_id,
            Conversation.status == ConversationStatus.WAITING_FOR_HUMAN,
        )
    )
    if conversation is None:
        raise HTTPException(404, "This chat is not waiting for a person")
    return conversation


OpenChat = Annotated[Conversation, Depends(waiting_chat)]


@router.get("")
async def list_waiting(manager: CurrentManager, session: Session) -> list[WaitingChat]:
    """Chats that need a reply first, the longest wait at the top. Then the answered ones."""

    def last(*senders: Sender):
        return func.max(Message.id).filter(Message.sender.in_(senders))

    ends = (
        select(
            Message.conversation_id,
            func.max(Message.created_at).label("updated_at"),
            last(Sender.CUSTOMER).label("asked"),
            func.coalesce(last(Sender.HUMAN), 0).label("answered"),
            # A customer who writes again while waiting must not lose their place.
            func.coalesce(last(Sender.AGENT, Sender.HUMAN), 0).label("place"),
        )
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Conversation.store_id == manager.store_id,
            Conversation.status == ConversationStatus.WAITING_FOR_HUMAN,
        )
        .group_by(Message.conversation_id)
        .subquery()
    )
    needs_reply = ends.c.asked > ends.c.answered
    rows = await session.execute(
        select(
            Conversation.id,
            User.name.label("customer_name"),
            func.left(Message.content, PREVIEW_LENGTH).label("preview"),
            needs_reply.label("needs_reply"),
            ends.c.updated_at,
        )
        .join(ends, ends.c.conversation_id == Conversation.id)
        .join(Message, Message.id == ends.c.asked)
        .join(User, User.id == Conversation.user_id)
        .order_by(needs_reply.desc(), case((needs_reply, ends.c.place), else_=-ends.c.place))
        .limit(LIST_LIMIT)
    )
    return [WaitingChat.model_validate(row, from_attributes=True) for row in rows]


@router.get("/{conversation_id}/messages")
async def read_chat(chat: OpenChat, session: Session) -> list[MessageOut]:
    return await load_messages(session, chat.id)


@router.post("/{conversation_id}/messages", status_code=201)
async def reply(chat: OpenChat, body: ReplyIn, session: Session) -> MessageOut:
    """The customer sees this in their chat, marked as written by the support team."""
    session.add(new_message(chat, Sender.HUMAN, body.content))
    await session.commit()
    return MessageOut(sender=Sender.HUMAN, content=body.content)


class StatusOut(BaseModel):
    status: ConversationStatus


async def _move(chat: Conversation, session: Session, to: ConversationStatus, note: str) -> None:
    """Tell the customer in their chat, and move it on, only if it still waits for a person."""
    moved = await session.scalar(
        update(Conversation)
        .where(
            Conversation.id == chat.id,
            Conversation.status == ConversationStatus.WAITING_FOR_HUMAN,
        )
        .values(status=to)
        .returning(Conversation.id)
    )
    if moved is None:  # another manager was quicker
        raise HTTPException(409, "This chat was already closed or given back")
    session.add(new_message(chat, Sender.AGENT, note))
    await session.commit()


@router.post("/{conversation_id}/close")
async def close_chat(chat: OpenChat, session: Session) -> StatusOut:
    """The case is done. The customer can rate the chat and start a new one."""
    await _move(chat, session, ConversationStatus.CLOSED, CLOSED_NOTE)
    return StatusOut(status=ConversationStatus.CLOSED)


@router.post("/{conversation_id}/hand-back")
async def hand_back(chat: OpenChat, session: Session) -> StatusOut:
    """The agent answers the customer's next message again."""
    await _move(chat, session, ConversationStatus.ACTIVE, HANDED_BACK_NOTE)
    return StatusOut(status=ConversationStatus.ACTIVE)
