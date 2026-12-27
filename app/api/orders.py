from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import CurrentUser, Session
from app.db.models import Order, ReturnStatus, User

router = APIRouter(prefix="/orders", tags=["orders"])


class ItemOut(BaseModel):
    id: int
    name: str
    category: str
    price_cents: int
    return_status: ReturnStatus | None


class OrderOut(BaseModel):
    number: str
    purchased_at: datetime
    tracking_number: str | None
    items: list[ItemOut]


async def owned_order(session: AsyncSession, user: User, number: str) -> Order | None:
    """Load an order only if it belongs to this user, in their store.

    Every tool must go through this.
    """
    return await session.scalar(
        select(Order).where(
            Order.store_id == user.store_id, Order.user_id == user.id, Order.number == number
        )
    )


async def all_owned_orders(session: AsyncSession, user: User) -> list[Order]:
    """Every order of this user in their store, newest first."""
    orders = await session.scalars(
        select(Order)
        .where(Order.store_id == user.store_id, Order.user_id == user.id)
        .order_by(Order.purchased_at.desc())
    )
    return list(orders)


@router.get("")
async def list_orders(user: CurrentUser, session: Session) -> list[OrderOut]:
    orders = await all_owned_orders(session, user)
    return [OrderOut.model_validate(o, from_attributes=True) for o in orders]


@router.get("/{number}")
async def get_order(number: str, user: CurrentUser, session: Session) -> OrderOut:
    order = await owned_order(session, user, number)
    if order is None:
        # Same answer for "missing" and "not yours", so order numbers cannot be probed.
        raise HTTPException(404, "Order not found")
    return OrderOut.model_validate(order, from_attributes=True)
