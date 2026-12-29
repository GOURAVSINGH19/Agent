"""Order status: the order is found by code, only the customer's own, and nothing changes."""

import httpx
import pytest

from app.api.orders import all_owned_orders
from app.db.models import User
from app.db.session import AdminSession, store_session
from app.tools import shipping
from app.tools.order_status import (
    ASK_WHICH,
    CARRIER_DOWN,
    NO_ORDERS,
    find_order_number,
    look_up_status,
)
from app.tools.returns import NOT_FOUND

MAYA, SAM, PINE_MAYA = 1, 2, 4


def said(*texts):
    roles = ["user", "assistant"] * len(texts)
    return [{"role": r, "content": t} for r, t in zip(roles, texts, strict=False)]


async def status(user_id, *texts):
    async with AdminSession() as session:
        user = await session.get_one(User, user_id)
    async with store_session(user.store_id) as session:
        orders = await all_owned_orders(session, user)
    return await look_up_status(user, orders, said(*texts))


async def test_the_carriers_live_status_is_given(shop):
    text = await status(MAYA, "Where is my order 1004?")
    assert "order 1004 (Running shoes): in transit" in text
    assert "Tracking number: TRK1004" in text


async def test_a_delivered_order(shop):
    text = await status(MAYA, "has #1001 arrived")
    assert "order 1001 (Cotton T-shirt): delivered" in text


async def test_each_store_reads_its_own_carrier_data(shop):
    text = await status(PINE_MAYA, "Where is order 1001?")
    assert "Rain jacket" in text and "delivered" in text


async def test_an_order_that_has_not_shipped(shop):
    text = await status(SAM, "where is order 1009")
    assert "has not shipped yet" in text
    assert "Pen set, Desk organizer" in text


@pytest.mark.parametrize(
    ("user_id", "texts", "expected"),
    [
        (MAYA, ["Where is order 1006?"], NOT_FOUND),  # Sam's order
        (PINE_MAYA, ["Where is my order 1002 from Harbor?"], NOT_FOUND),  # another store
        (MAYA, ["Where is my parcel?"], ASK_WHICH),  # several orders
    ],
)
async def test_only_the_customers_own_orders(shop, user_id, texts, expected):
    assert await status(user_id, *texts) == expected


async def test_the_number_can_come_from_an_earlier_message(shop):
    text = await status(MAYA, "Where is order 1004?", "Which order?", "any news? it's late")
    assert "order 1004" in text


async def test_a_customer_with_no_orders(shop, unlinked):
    async with AdminSession() as session:
        user = await session.get_one(User, MAYA)
    assert await look_up_status(user, [], said("where is my order")) == NO_ORDERS


async def test_a_carrier_that_is_down_is_said_honestly(shop, monkeypatch):
    async def down(*args, **kwargs):
        raise httpx.ConnectError("no answer")

    monkeypatch.setattr(shipping, "get_shipment_status", down)
    assert await status(MAYA, "Where is my order 1004?") == CARRIER_DOWN.format(number="1004")


def test_a_price_is_not_an_order_number():
    class Order:
        def __init__(self, number):
            self.number = number

    orders = [Order("1004"), Order("1001")]
    assert find_order_number(orders, said("I paid $120, where is it?")) is None
    assert find_order_number(orders, said("I paid $120 for order 1004")) == "1004"
    assert find_order_number(orders, said("order #77")) == "77"
