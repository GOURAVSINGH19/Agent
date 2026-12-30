"""Submits a return: the rules decide, the database remembers, then the tools act."""

import argparse
import asyncio
import logging
import uuid
from datetime import datetime

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.return_planner import ReturnDetails
from app.api.orders import owned_order
from app.db.models import (
    Approval,
    Conversation,
    Message,
    Order,
    OrderItem,
    ReturnRequest,
    ReturnStatus,
    Sender,
    Store,
    User,
)
from app.db.session import SessionLocal, engine, store_session
from app.policy.rules import check_return, refund_needs_manager
from app.tools import payments, store

logger = logging.getLogger(__name__)

ASK_ORDER = "Nothing was done yet. Ask which order or item they want to return."
ASK_CONDITION = (
    "Nothing was done yet. Order {number} is for: {item}. Say this item by name, even if "
    "the customer called it something else, and ask if it is the right one and if it is "
    "unused or only tried on, undamaged, and has all its parts."
)
NOT_FOUND = "Nothing was done. This order is not on the customer's account."
DECLINED = "The return was declined."
ALREADY = (
    "This item was already returned in an earlier request, so no new return was made. "
    "Tell the customer that. "
)
ASK_ITEM = (
    "Nothing was done yet. Order {number} has several items: {items}. Ask which one they "
    "want to {action}."
)
BEING_EXCHANGED = (
    "Nothing was done. The {item} is already being exchanged, so it cannot also be "
    "returned. Tell the customer that, and offer a person."
)


def pick_item(order: Order, wanted: str) -> OrderItem | None:
    """The item the customer means, or None if the order has several and it is unclear."""
    if len(order.items) == 1:
        return order.items[0]
    wanted = wanted.strip().lower()
    if not wanted:
        return None
    found = [i for i in order.items if wanted in i.name.lower() or i.name.lower() in wanted]
    return found[0] if len(found) == 1 else None


def item_names(order: Order) -> str:
    return ", ".join(item.name for item in order.items)


async def submit_return(
    user: User, conversation_id: uuid.UUID, details: ReturnDetails, now: datetime
) -> str:
    """Try to return an item. Returns what happened, for the Q&A agent to explain."""
    number = details.order_number.strip().lstrip("#")
    if not number:
        return ASK_ORDER

    async with store_session(user.store_id) as session:
        order = await owned_order(session, user, number)
        if order is None:
            return NOT_FOUND
        item = pick_item(order, details.item)
        if item is None:
            return ASK_ITEM.format(number=order.number, items=item_names(order), action="return")
        if item.exchange_request is not None:
            return BEING_EXCHANGED.format(item=item.name)

        earlier = ALREADY
        if item.return_request is None:
            decision = check_return(
                user.store.policy,
                purchased_at=order.purchased_at,
                now=now,
                good_condition=details.condition != "bad",
            )
            if not decision.allowed:
                return f"{DECLINED} {decision.reason}"
            if details.condition == "unknown":
                return ASK_CONDITION.format(number=order.number, item=item.name)
            await _save(session, user, conversation_id, item, details.reason)
            earlier = ""

        request = item.return_request
        if request.status is ReturnStatus.APPROVED:
            earlier = ""  # it is paid now, so this is news
            async with store.client(user.store.slug) as http:
                await finish_return(session, http, request)
        return earlier + describe(request)


async def _save(
    session: AsyncSession, user: User, conversation_id: uuid.UUID, item: OrderItem, reason: str
) -> None:
    needs_manager = refund_needs_manager(user.store.policy, item.price_cents)
    request = ReturnRequest(
        store_id=user.store_id,
        item=item,
        conversation_id=conversation_id,
        reason=reason,
        refund_cents=item.price_cents,
        status=ReturnStatus.PENDING_APPROVAL if needs_manager else ReturnStatus.APPROVED,
    )
    session.add(request)
    if needs_manager:
        await session.flush()  # gives the request its id
        session.add(Approval(store_id=user.store_id, return_request_id=request.id))
    await session.commit()


async def finish_return(
    session: AsyncSession, http: httpx.AsyncClient, request: ReturnRequest
) -> None:
    """Create the RMA and pay the refund. Safe to repeat after a crash."""
    if request.status is not ReturnStatus.APPROVED:
        raise ValueError(f"A {request.status} return must not be paid")
    await session.commit()  # hold no database connection while other companies answer
    item, key = request.item, request.idempotency_key

    if request.rma_id is None:
        request.rma_id = await store.create_authorization(
            http,
            order_number=item.order.number,
            item_id=item.id,
            kind="return",
            idempotency_key=key,
        )
        await session.commit()

    request.stripe_refund_id = await payments.refund(
        http,
        item.order,
        amount_cents=request.refund_cents,
        idempotency_key=key,
        first_tried_at=request.created_at,
    )
    request.status = ReturnStatus.REFUNDED
    await session.commit()


def describe(request: ReturnRequest) -> str:
    refund = f"${request.refund_cents / 100:.2f} for the {request.item.name}"
    match request.status:
        case ReturnStatus.REFUNDED:
            return (
                f"The return was accepted. {refund} was refunded to the original payment "
                f"method. Return number: {request.rma_id}."
            )
        case ReturnStatus.PENDING_APPROVAL:
            return (
                f"The return was saved. The refund of {refund} is waiting for a manager. "
                "It is not approved yet, and nothing was paid."
            )
        case ReturnStatus.REJECTED:
            return f"A manager rejected the refund of {refund}. Nothing was paid."
        case ReturnStatus.APPROVED:
            return f"The refund of {refund} is approved, but not paid yet."


async def after_decision(return_request_id: uuid.UUID, store_id: int) -> None:
    """A manager has decided: pay if it was a yes, and tell the customer in their chat.

    It never raises, because the decision is already saved.
    """
    try:
        async with store_session(store_id) as session:
            request = await session.get_one(ReturnRequest, return_request_id)
            if request.status is ReturnStatus.APPROVED:
                slug = await session.scalar(select(Store.slug).where(Store.id == request.store_id))
                try:
                    async with store.client(slug) as http:
                        await finish_return(session, http, request)
                except Exception:
                    logger.exception("Return %s is approved but not paid", request.id)
                    await session.rollback()
                    await session.refresh(request)
            await _tell_customer(session, request)
    except Exception:
        logger.exception("Could not tell the customer about return %s", return_request_id)


async def _tell_customer(session: AsyncSession, request: ReturnRequest) -> None:
    """Add a message to the customer's newest chat. Written by code, so no model is needed."""
    refund = f"${request.refund_cents / 100:.2f} for the {request.item.name}"
    match request.status:
        case ReturnStatus.REFUNDED:
            text = (
                f"Good news: a manager approved your return. {refund} was refunded to your "
                f"original payment method. Return number: {request.rma_id}."
            )
        case ReturnStatus.APPROVED:
            text = f"A manager approved your refund of {refund}. It has not been paid yet."
        case ReturnStatus.REJECTED:
            text = f"A manager did not approve the refund of {refund}, so nothing was paid."
        case _:
            return
    conversation_id = await session.scalar(
        select(Conversation.id)
        .where(
            Conversation.store_id == request.store_id,
            Conversation.user_id == request.item.order.user_id,
        )
        .order_by(Conversation.created_at.desc())
        .limit(1)
    )
    if conversation_id is None:
        return
    session.add(
        Message(
            store_id=request.store_id,
            conversation_id=conversation_id,
            sender=Sender.AGENT,
            content=text,
        )
    )
    await session.commit()


async def finish_approved_returns() -> tuple[int, int]:
    """Pay every approved return that has no refund yet. Returns (paid, failed)."""
    async with SessionLocal() as session:
        store_ids = list(await session.scalars(select(func.all_store_ids())))
    paid = failed = 0
    for store_id in store_ids:
        async with store_session(store_id) as session:
            slug = await session.scalar(select(Store.slug).where(Store.id == store_id))
            found = await session.scalars(
                select(ReturnRequest).where(ReturnRequest.status == ReturnStatus.APPROVED)
            )
            for request in found.all():
                request_id = request.id
                try:
                    async with store.client(slug) as http:
                        await finish_return(session, http, request)
                    paid += 1
                except Exception:
                    logger.exception("Return %s is still not paid", request_id)
                    # One failure must not spoil the session for the others.
                    await session.rollback()
                    failed += 1
    return paid, failed


async def main(every_minutes: float | None = None) -> None:
    """Pay what is owed once, or again every few minutes until stopped."""
    try:
        while True:
            paid, failed = await finish_approved_returns()
            print(f"Paid {paid} returns, {failed} failed", flush=True)
            if every_minutes is None:
                return
            await asyncio.sleep(every_minutes * 60)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Pay approved returns that are not paid yet.")
    parser.add_argument("--every", type=float, metavar="MINUTES", help="keep running")
    asyncio.run(main(parser.parse_args().every))
