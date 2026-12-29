"""The exchange flow: rules in code, one exchange per item, an RMA and never a refund."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.agents.exchange_planner import ExchangeDetails
from app.db.models import Conversation, ExchangeRequest, User
from app.db.session import AdminSession
from app.tools import store
from app.tools.exchanges import (
    ALREADY,
    ASK_ORDER,
    BEING_RETURNED,
    DECLINED,
    OPENED,
    WANTED,
    submit_exchange,
)
from app.tools.returns import NOT_FOUND
from tests.test_returns import submit as submit_return

MAYA, SAM, PINE_MAYA = 1, 2, 4


async def exchange(user_id, number, *, item="", condition="good", opened="no", wanted="size L"):
    async with AdminSession() as session:
        user = await session.get_one(User, user_id)
        conversation = Conversation(store_id=user.store_id, user_id=user.id)
        session.add(conversation)
        await session.commit()
    details = ExchangeDetails(
        order_number=number,
        item=item,
        condition=condition,
        opened=opened,
        wanted=wanted,
        reason="too small",
    )
    return await submit_exchange(user, conversation.id, details, datetime.now(UTC))


async def saved():
    async with AdminSession() as session:
        return list(await session.scalars(select(ExchangeRequest)))


async def test_a_good_exchange_gets_an_rma_and_no_refund(shop):
    text = await exchange(MAYA, "1001", wanted="size large")
    [request] = await saved()
    assert request.rma_id and request.rma_id in text
    assert request.wanted == "size large"
    assert "The exchange was accepted: the Cotton T-shirt for size large" in text
    assert "Nothing was refunded" in text
    assert shop == {}  # no money moved


@pytest.mark.parametrize(
    ("user_id", "number", "kwargs", "expected"),
    [
        (SAM, "1005", {"opened": "yes"}, f"{DECLINED} Opened food cannot be exchanged."),
        (MAYA, "1001", {"condition": "bad"}, "not in good condition"),
        (MAYA, "1006", {}, NOT_FOUND),  # Sam's order
        (PINE_MAYA, "1002", {}, NOT_FOUND),  # an order at the other store
        (MAYA, "", {}, ASK_ORDER),
        (SAM, "1005", {"opened": "unknown"}, OPENED),  # food: ask before accepting
        (MAYA, "1001", {"condition": "unknown"}, "Order 1001 is for: Cotton T-shirt."),
        (MAYA, "1001", {"wanted": ""}, WANTED),
        (SAM, "1009", {}, "Order 1009 has several items: Pen set, Desk organizer"),
    ],
)
async def test_nothing_is_saved_when_an_exchange_is_not_possible(
    shop, user_id, number, kwargs, expected
):
    assert expected in await exchange(user_id, number, **kwargs)
    assert await saved() == []


async def test_opened_clothes_can_still_be_exchanged(shop):
    await exchange(MAYA, "1001", opened="yes")
    assert len(await saved()) == 1


async def test_the_item_is_picked_from_an_order_with_several(shop):
    text = await exchange(SAM, "1009", item="desk organiser", wanted="in black")
    assert "Order 1009 has several" in text  # "organiser" is not the item's name
    text = await exchange(SAM, "1009", item="Desk organizer", wanted="in black")
    [request] = await saved()
    assert request.item.name == "Desk organizer"
    assert "the Desk organizer for in black" in text


async def test_asking_again_does_not_make_a_second_exchange(shop):
    first = await exchange(MAYA, "1001")
    assert await exchange(MAYA, "1001") == ALREADY + first
    assert len(await saved()) == 1


async def test_an_item_being_returned_cannot_be_exchanged(shop):
    await submit_return(MAYA, "1001")
    assert await exchange(MAYA, "1001") == BEING_RETURNED.format(item="Cotton T-shirt")
    assert await saved() == []


async def test_an_item_being_exchanged_cannot_be_returned(shop):
    await exchange(MAYA, "1001")
    assert "already being exchanged" in await submit_return(MAYA, "1001")
    assert shop == {}


async def test_a_failed_rma_is_made_when_asked_again(shop, monkeypatch):
    real = store.create_authorization

    async def broken(*args, **kwargs):
        raise RuntimeError("the store is down")

    with monkeypatch.context() as patch:
        patch.setattr(store, "create_authorization", broken)
        with pytest.raises(RuntimeError):
            await exchange(MAYA, "1001")
    [request] = await saved()
    assert request.rma_id is None

    monkeypatch.setattr(store, "create_authorization", real)
    text = await exchange(MAYA, "1001")
    [request] = await saved()
    assert request.rma_id and request.rma_id in text
