"""The numbers behind the goals in docs/HLD.md section 1, for a store's managers."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import exists, func, select

from app.api.auth import CurrentManager, Session
from app.api.limits import month_start
from app.db.models import (
    Approval,
    Conversation,
    ConversationStatus,
    Message,
    ReplyTrace,
    ReturnRequest,
    Sender,
    Store,
)

router = APIRouter(prefix="/metrics", tags=["metrics"])


class Percentiles(BaseModel):
    p50_ms: int | None
    p95_ms: int | None


class MetricsOut(BaseModel):
    since: datetime
    chats: int
    # Chats where no person replied or decided a refund, and none waits for one.
    chats_without_a_person: int
    automation_rate: float | None
    ratings: int
    csat: float | None
    replies: int
    first_text: Percentiles
    answer: Percentiles
    outcomes: dict[str, int]
    tokens_this_month: int
    monthly_token_limit: int


@router.get("")
async def store_metrics(
    manager: CurrentManager, session: Session, days: int = Query(30, ge=1, le=365)
) -> MetricsOut:
    """Automation, CSAT, response times and outcomes of the manager's own store."""
    store_id = manager.store_id
    since = datetime.now(UTC) - timedelta(days=days)
    in_period = (Conversation.store_id == store_id, Conversation.created_at >= since)
    replied = exists().where(
        Message.conversation_id == Conversation.id, Message.sender != Sender.CUSTOMER
    )
    person = exists().where(
        Message.conversation_id == Conversation.id, Message.sender == Sender.HUMAN
    )
    approval = (
        exists()
        .where(ReturnRequest.conversation_id == Conversation.id)
        .where(Approval.return_request_id == ReturnRequest.id, Approval.decided_by.is_not(None))
    )
    chats = await session.scalar(select(func.count()).where(*in_period, replied)) or 0
    automated = (
        await session.scalar(
            select(func.count()).where(
                *in_period,
                replied,
                ~person,
                ~approval,
                Conversation.status != ConversationStatus.WAITING_FOR_HUMAN,
            )
        )
        or 0
    )
    ratings, csat = (
        await session.execute(
            select(func.count(Conversation.rating), func.avg(Conversation.rating)).where(*in_period)
        )
    ).one()

    traces = (ReplyTrace.store_id == store_id, ReplyTrace.created_at >= since)

    async def percentiles(column) -> Percentiles:
        p50, p95 = (
            await session.execute(
                select(
                    func.percentile_cont(0.5).within_group(column),
                    func.percentile_cont(0.95).within_group(column),
                ).where(*traces, column.is_not(None))
            )
        ).one()
        return Percentiles(
            p50_ms=None if p50 is None else round(p50), p95_ms=None if p95 is None else round(p95)
        )

    replies = await session.scalar(select(func.count()).where(*traces)) or 0
    outcomes = dict(
        (
            await session.execute(
                select(ReplyTrace.outcome, func.count())
                .where(*traces, ReplyTrace.outcome.is_not(None))
                .group_by(ReplyTrace.outcome)
            )
        ).all()
    )
    tokens = await session.scalar(
        select(
            func.coalesce(func.sum(ReplyTrace.input_tokens + ReplyTrace.output_tokens), 0)
        ).where(
            ReplyTrace.store_id == store_id,
            ReplyTrace.created_at >= month_start(datetime.now(UTC)),
        )
    )
    limit = await session.scalar(select(Store.monthly_token_limit).where(Store.id == store_id))
    return MetricsOut(
        since=since,
        chats=chats,
        chats_without_a_person=automated,
        automation_rate=automated / chats if chats else None,
        ratings=ratings,
        csat=None if csat is None else round(float(csat), 2),
        replies=replies,
        first_text=await percentiles(ReplyTrace.first_text_ms),
        answer=await percentiles(ReplyTrace.answer_ms),
        outcomes=outcomes,
        tokens_this_month=tokens,
        monthly_token_limit=limit,
    )
