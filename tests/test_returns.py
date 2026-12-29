import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.agents.return_planner import ReturnDetails
from app.db.models import Approval, Conversation, ReturnRequest, ReturnStatus, User
from app.db.session import AdminSession
from app.tools import payments, store
from app.tools.returns import (
    ALREADY,
    ASK_ORDER,
    NOT_FOUND,
    finish_approved_returns,
    finish_return,
    submit_return,
)

MAYA, SAM, PINE_MAYA = 1, 2, 4


async def submit(user_id, order_number, condition="good"):
    async with AdminSession() as session:
        user = await session.get_one(User, user_id)
        conversation = Conversation(store_id=user.store_id, user_id=user.id)
        session.add(conversation)
        await session.commit()
    details = ReturnDetails(
        item="", order_number=order_number, condition=condition, reason="not for me"
    )
    return await submit_return(user, conversation.id, details, datetime.now(UTC))


async def saved():
    async with AdminSession() as session:
        return list(await session.scalars(select(ReturnRequest)))


async def test_a_small_refund_is_paid_at_once(shop):
    text = await submit(MAYA, "#1001")
    [request] = await saved()
    assert request.status is ReturnStatus.REFUNDED
    assert request.rma_id and request.stripe_refund_id
    assert "$28.00 for the Cotton T-shirt was refunded" in text and request.rma_id in text


async def test_a_refund_at_the_limit_waits_for_a_manager(shop):
    text = await submit(SAM, "1007")  # exactly $50.00
    [request] = await saved()
    assert request.status is ReturnStatus.PENDING_APPROVAL
    assert request.rma_id is None and request.stripe_refund_id is None
    assert "waiting for a manager" in text
    async with AdminSession() as session:
        approval = await session.scalar(select(Approval))
        assert approval.return_request_id == request.id


@pytest.mark.parametrize(
    ("user_id", "order_number", "condition", "expected"),
    [
        (MAYA, "1003", "good", "30 or more days ago"),
        (MAYA, "1003", "unknown", "30 or more days ago"),  # no point in asking first
        (SAM, "1008", "good", "30 or more days ago"),  # exactly 30 days
        (PINE_MAYA, "1001", "good", "14 or more days ago"),
        (MAYA, "1001", "bad", "not in good condition"),
        (MAYA, "1006", "good", NOT_FOUND),  # Sam's order
        (PINE_MAYA, "1002", "good", NOT_FOUND),  # an order at the other store
        (MAYA, "", "good", ASK_ORDER),
        (MAYA, "1001", "unknown", "Order 1001 is for: Cotton T-shirt."),
    ],
)
async def test_nothing_is_saved_when_a_return_is_not_possible(
    shop, user_id, order_number, condition, expected
):
    assert expected in await submit(user_id, order_number, condition)
    assert await saved() == []


async def test_each_store_uses_its_own_limit(shop):
    await submit(PINE_MAYA, "2002")  # $80: over Harbor's limit, under Pine's
    [request] = await saved()
    assert request.status is ReturnStatus.REFUNDED


async def test_asking_again_does_not_pay_again(shop):
    first = await submit(MAYA, "1001")
    assert ALREADY not in first
    assert await submit(MAYA, "1001") == ALREADY + first
    assert len(await saved()) == 1
    assert len(shop) == 1


async def test_two_requests_at_the_same_moment_pay_once(shop):
    await asyncio.gather(submit(MAYA, "1001"), submit(MAYA, "1001"), return_exceptions=True)
    assert len(await saved()) == 1
    assert len(shop) == 1


async def test_an_interrupted_refund_is_finished_later(shop, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("the payment service is down")

    with monkeypatch.context() as patch:
        patch.setattr(payments, "refund", broken)
        with pytest.raises(RuntimeError):
            await submit(MAYA, "1001")
        [request] = await saved()
        assert request.status is ReturnStatus.APPROVED and request.rma_id
        assert await finish_approved_returns() == (0, 1)

    assert await finish_approved_returns() == (1, 0)
    [finished] = await saved()
    assert finished.status is ReturnStatus.REFUNDED
    assert finished.rma_id == request.rma_id
    assert await finish_approved_returns() == (0, 0)


async def test_a_refund_with_a_lost_answer_is_not_paid_twice(shop, monkeypatch):
    real_refund = payments.refund

    async def paid_but_no_answer(*args, **kwargs):
        await real_refund(*args, **kwargs)
        raise TimeoutError

    with monkeypatch.context() as patch:
        patch.setattr(payments, "refund", paid_but_no_answer)
        with pytest.raises(TimeoutError):
            await submit(MAYA, "1001")

    # We cannot know if the money was sent, so we try again with the same key.
    assert await finish_approved_returns() == (1, 0)
    assert len(shop) == 1


async def test_a_return_that_waits_for_a_manager_is_never_paid(shop):
    await submit(SAM, "1007")
    assert await finish_approved_returns() == (0, 0)
    [request] = await saved()
    async with AdminSession() as session, store.client("harbor") as http:
        with pytest.raises(ValueError):
            await finish_return(session, http, request)
    assert len(shop) == 0


async def test_an_order_with_several_items_asks_which_one(shop):
    text = await submit(SAM, "1009")
    assert "Order 1009 has several items: Pen set, Desk organizer" in text
    assert "want to return" in text
    assert await saved() == []


async def test_the_item_is_picked_from_an_order_with_several(shop):
    async with AdminSession() as session:
        user = await session.get_one(User, SAM)
        conversation = Conversation(store_id=user.store_id, user_id=user.id)
        session.add(conversation)
        await session.commit()
    details = ReturnDetails(order_number="1009", item="pen set", condition="good", reason="r")
    text = await submit_return(user, conversation.id, details, datetime.now(UTC))
    [request] = await saved()
    assert request.item.name == "Pen set"
    assert "$9.00 for the Pen set was refunded" in text
