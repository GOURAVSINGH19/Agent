"""Checks on a customer's message before the model sees it: card numbers, floods and cost.

All counts come from the database, so they hold across several API copies.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Conversation, Message, ReplyTrace, Sender, Store, User

CARD_REMOVED = "[card number removed]"
# 13 to 19 digits, maybe split by spaces or dashes, as card numbers are written.
_CARD_LIKE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
DUPLICATE_SECONDS = 10


def hide_card_numbers(text: str) -> str:
    """Replace anything that is a valid card number, so it is never saved or sent to a model.

    The Luhn check keeps order numbers, phone numbers and dates as they are.
    """
    return _CARD_LIKE.sub(
        lambda found: CARD_REMOVED if _luhn(re.sub(r"\D", "", found.group())) else found.group(),
        text,
    )


def _luhn(digits: str) -> bool:
    total = 0
    for position, digit in enumerate(reversed(digits)):
        n = int(digit)
        if position % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


async def check_rate(session: AsyncSession, user: User) -> None:
    """Refuse a message past the per-minute or per-hour limit of this person."""
    settings = get_settings()
    for window, limit in (
        (timedelta(minutes=1), settings.messages_per_minute),
        (timedelta(hours=1), settings.messages_per_hour),
    ):
        sent = await session.scalar(
            select(func.count())
            .select_from(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Conversation.store_id == user.store_id,
                Conversation.user_id == user.id,
                Message.sender == Sender.CUSTOMER,
                Message.created_at > func.now() - window,
            )
        )
        if sent >= limit:
            raise HTTPException(
                429,
                "Too many messages. Please wait a moment and try again.",
                headers={"Retry-After": str(int(window.total_seconds()))},
            )


async def check_duplicate(session: AsyncSession, conversation_id: uuid.UUID, content: str) -> None:
    """Refuse the same text sent again within seconds, such as a double click or a retry."""
    last = await session.scalar(
        select(Message.content)
        .where(
            Message.conversation_id == conversation_id,
            Message.sender == Sender.CUSTOMER,
            Message.created_at > func.now() - timedelta(seconds=DUPLICATE_SECONDS),
        )
        .order_by(Message.id.desc())
        .limit(1)
    )
    if last == content:
        raise HTTPException(409, "This message was already sent.")


def month_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def over_token_limit(session: AsyncSession, store_id: int) -> bool:
    """Whether the store's chats used up this month's model tokens."""
    limit = await session.scalar(select(Store.monthly_token_limit).where(Store.id == store_id))
    used = await session.scalar(
        select(
            func.coalesce(func.sum(ReplyTrace.input_tokens + ReplyTrace.output_tokens), 0)
        ).where(
            ReplyTrace.store_id == store_id,
            ReplyTrace.created_at >= month_start(datetime.now(UTC)),
        )
    )
    return used >= limit
