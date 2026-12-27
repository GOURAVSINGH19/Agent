"""Lets customers see how each of their own requests was handled."""

import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import and_, func, select

from app.api.auth import CurrentUser, Session
from app.db.models import (
    Conversation,
    Message,
    ReplyTrace,
    ReturnRequest,
    ReturnStatus,
    Route,
    Sender,
)

router = APIRouter(prefix="/traces", tags=["traces"])

LIST_LIMIT = 50
QUESTION_LENGTH = 200


class ReturnOut(BaseModel):
    item_name: str
    refund_cents: int
    status: ReturnStatus


class TraceOut(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    question: str
    finished_at: datetime
    route: Route | None
    # Only whether something broke. The saved reason is about our systems, so it stays inside.
    failed: bool
    model: str | None
    model_calls: int
    input_tokens: int
    output_tokens: int
    answer_ms: int | None
    total_ms: int
    return_request: ReturnOut | None


@router.get("")
async def list_traces(user: CurrentUser, session: Session) -> list[TraceOut]:
    """This customer's requests, newest first, with the return that each one started."""
    # A trace holds no chat text. It is saved right after its reply, so the customer's last
    # message before it is the one it answers.
    question = (
        select(func.left(Message.content, QUESTION_LENGTH))
        .where(
            Message.conversation_id == ReplyTrace.conversation_id,
            Message.sender == Sender.CUSTOMER,
            Message.created_at <= ReplyTrace.created_at,
        )
        .order_by(Message.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    duration = func.make_interval(0, 0, 0, 0, 0, 0, ReplyTrace.total_ms / 1000.0)
    started_here = and_(
        ReturnRequest.store_id == ReplyTrace.store_id,
        ReturnRequest.conversation_id == ReplyTrace.conversation_id,
        ReturnRequest.created_at.between(ReplyTrace.created_at - duration, ReplyTrace.created_at),
    )
    rows = await session.execute(
        select(ReplyTrace, question, ReturnRequest)
        .join(Conversation, Conversation.id == ReplyTrace.conversation_id)
        .outerjoin(ReturnRequest, started_here)
        .where(Conversation.store_id == user.store_id, Conversation.user_id == user.id)
        .order_by(ReplyTrace.created_at.desc())
        .limit(LIST_LIMIT)
    )
    return [_out(trace, text or "", request) for trace, text, request in rows]


def _out(trace: ReplyTrace, question: str, request: ReturnRequest | None) -> TraceOut:
    return TraceOut(
        id=trace.id,
        conversation_id=trace.conversation_id,
        question=question,
        finished_at=trace.created_at,
        route=trace.route,
        failed=trace.error is not None,
        model=trace.model,
        model_calls=trace.model_calls,
        input_tokens=trace.input_tokens,
        output_tokens=trace.output_tokens,
        answer_ms=trace.answer_ms,
        total_ms=trace.total_ms,
        return_request=request
        and ReturnOut(
            item_name=request.item.name, refund_cents=request.refund_cents, status=request.status
        ),
    )
