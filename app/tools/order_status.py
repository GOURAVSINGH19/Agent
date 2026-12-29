"""Looks up the live delivery status of one of the customer's orders. Changes nothing.

The order is found by plain code, not by the model: a number in the customer's messages,
newest first, or their only order. Only their own orders can be looked up.
"""

import re

import httpx

from app.db.models import Order, User
from app.llm.client import ChatMessage
from app.tools import shipping, store
from app.tools.returns import NOT_FOUND

ASK_WHICH = "Nothing was done. Ask which order they mean."
NO_ORDERS = "Nothing was done. This customer has no orders."
NOT_SHIPPED = (
    "Nothing was changed. Order {number} ({items}) has not shipped yet, so it has no "
    "tracking number."
)
STATUS = (
    "Nothing was changed. The carrier's live status for order {number} ({items}): {status}. "
    "Tracking number: {tracking}."
)
CARRIER_DOWN = (
    "Nothing was changed. The delivery service did not answer, so the live status of order "
    "{number} is unknown. Say so honestly and offer a person."
)
# The carrier's codes, in words for the customer.
WORDS = {
    "label_created": "the label is made and the carrier has not collected it yet",
    "in_transit": "in transit",
    "out_for_delivery": "out for delivery",
    "delivered": "delivered",
    "exception": "delayed by a delivery problem",
}
_ORDER_WORDS = re.compile(r"\border\s*(?:number\s*)?#?\s*(\d+)", re.IGNORECASE)


def find_order_number(orders: list[Order], history: list[ChatMessage]) -> str | None:
    """The order number the customer means, newest message first. It may not be theirs."""
    owned = {order.number for order in orders}
    for message in reversed(history):
        if message["role"] != "user":
            continue
        text = message["content"]
        for number in re.findall(r"\d+", text):
            if number in owned:
                return number
        if found := _ORDER_WORDS.search(text):
            return found.group(1)
    return None


async def look_up_status(user: User, orders: list[Order], history: list[ChatMessage]) -> str:
    """What the carrier says about the order, for the Q&A agent to explain."""
    number = find_order_number(orders, history)
    if number is None:
        if not orders:
            return NO_ORDERS
        if len(orders) > 1:
            return ASK_WHICH
        number = orders[0].number
    order = next((o for o in orders if o.number == number), None)
    if order is None:
        return NOT_FOUND
    items = ", ".join(item.name for item in order.items)
    if order.tracking_number is None:
        return NOT_SHIPPED.format(number=order.number, items=items)
    try:
        async with store.client(user.store.slug) as http:
            code = await shipping.get_shipment_status(http, order.tracking_number)
    except httpx.HTTPError:
        return CARRIER_DOWN.format(number=order.number)
    return STATUS.format(
        number=order.number,
        items=items,
        status=WORDS.get(code, code.replace("_", " ")),
        tracking=order.tracking_number,
    )
