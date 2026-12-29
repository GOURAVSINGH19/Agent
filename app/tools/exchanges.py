"""Submits an exchange: the rules decide, the database remembers, then the store makes an RMA.

No money moves. The customer sends the item back, and a person on the store's team checks
stock and sends the new one.
"""

import uuid
from datetime import datetime

from app.agents.exchange_planner import ExchangeDetails
from app.api.orders import owned_order
from app.db.models import ExchangeRequest, OrderItem, User
from app.db.session import store_session
from app.policy.rules import check_exchange
from app.tools import store
from app.tools.returns import ASK_ITEM, NOT_FOUND, item_names, pick_item

ASK_ORDER = "Nothing was done yet. Ask which order or item they want to exchange."
ASK_DETAILS = (
    "Nothing was done yet. Order {number} is for: {item}. Say this item by name, even if the "
    "customer called it something else, and ask {questions}."
)
CONDITION = "if it is unused or only tried on, undamaged, and has all its parts"
OPENED = "if it has been opened"
WANTED = "what they would like instead, such as another size or colour"
DECLINED = "The exchange was declined."
ALREADY = (
    "This item already has an exchange from an earlier request, so no new one was made. "
    "Tell the customer that. "
)
BEING_RETURNED = (
    "Nothing was done. The {item} is already being returned, so it cannot also be "
    "exchanged. Tell the customer that, and offer a person."
)


async def submit_exchange(
    user: User, conversation_id: uuid.UUID, details: ExchangeDetails, now: datetime
) -> str:
    """Try to exchange an item. Returns what happened, for the Q&A agent to explain."""
    number = details.order_number.strip().lstrip("#")
    if not number:
        return ASK_ORDER

    async with store_session(user.store_id) as session:
        order = await owned_order(session, user, number)
        if order is None:
            return NOT_FOUND
        item = pick_item(order, details.item)
        if item is None:
            return ASK_ITEM.format(number=order.number, items=item_names(order), action="exchange")
        if item.return_request is not None:
            return BEING_RETURNED.format(item=item.name)

        earlier = ALREADY
        if item.exchange_request is None:
            decision = check_exchange(
                user.store.policy,
                category=item.category,
                opened=details.opened == "yes",
                good_condition=details.condition != "bad",
            )
            if not decision.allowed:
                return f"{DECLINED} {decision.reason}"
            questions = _questions(user, item, details)
            if questions:
                return ASK_DETAILS.format(
                    number=order.number, item=item.name, questions=" and ".join(questions)
                )
            session.add(
                ExchangeRequest(
                    store_id=user.store_id,
                    item=item,
                    conversation_id=conversation_id,
                    wanted=details.wanted.strip(),
                    reason=details.reason,
                )
            )
            await session.commit()
            earlier = ""

        request = item.exchange_request
        if request.rma_id is None:
            # Also finishes an exchange whose RMA failed last time. The key stops a second RMA.
            await session.commit()  # hold no database connection while the store answers
            async with store.client(user.store.slug) as http:
                request.rma_id = await store.create_authorization(
                    http,
                    order_number=order.number,
                    item_id=item.id,
                    kind="exchange",
                    idempotency_key=request.idempotency_key,
                )
            await session.commit()
        return earlier + describe(request)


def _questions(user: User, item: OrderItem, details: ExchangeDetails) -> list[str]:
    """What is still missing before the exchange can be accepted."""
    questions = []
    if details.condition == "unknown":
        questions.append(CONDITION)
    if details.opened == "unknown" and item.category in user.store.policy.no_exchange_once_opened:
        questions.append(OPENED)
    if not details.wanted.strip():
        questions.append(WANTED)
    return questions


def describe(request: ExchangeRequest) -> str:
    name = request.item.name
    return (
        f"The exchange was accepted: the {name} for {request.wanted}. "
        f"Return number: {request.rma_id}. The customer sends the {name} back. A person on "
        "our team checks stock and sends the new item, or contacts the customer if it is out "
        "of stock. Nothing was refunded."
    )
