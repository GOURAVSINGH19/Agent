"""Managers set their store's limits and add the other managers."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError

from app.api.auth import CurrentManager, Session
from app.db.models import Role, Store, User
from app.policy.check import policy_mismatches
from app.policy.files import POLICY_FOLDER
from app.policy.rules import StorePolicy

router = APIRouter(prefix="/store", tags=["store settings"])

# The kinds of item a store sells. Opened items of the chosen kinds cannot be exchanged.
Category = Literal[
    "accessories", "apparel", "electronics", "food", "footwear", "home", "stationery"
]


class SettingsIn(BaseModel):
    return_window_days: int = Field(ge=1, le=365)
    auto_refund_limit_cents: int = Field(ge=0, le=10_000_00)
    no_exchange_once_opened: list[Category] = Field(max_length=20)


class SettingsOut(SettingsIn):
    name: str


# Enough to catch a typo. Clerk verifies the address when the manager signs in.
Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
]


class ManagerIn(BaseModel):
    email: Email
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ManagerOut(BaseModel):
    email: str
    name: str
    # False until they sign in for the first time with this email.
    joined: bool


def _settings(store: Store) -> SettingsOut:
    return SettingsOut(
        name=store.name,
        return_window_days=store.return_window_days,
        auto_refund_limit_cents=store.auto_refund_limit_cents,
        no_exchange_once_opened=sorted(store.no_exchange_once_opened),
    )


@router.get("/settings")
async def read_settings(manager: CurrentManager, session: Session) -> SettingsOut:
    return _settings(await session.get_one(Store, manager.store_id))


@router.put("/settings")
async def change_settings(
    body: SettingsIn, manager: CurrentManager, session: Session
) -> SettingsOut:
    """Refused while the store's policy text says other limits, so the two never disagree."""
    store = await session.get_one(Store, manager.store_id)
    wanted = StorePolicy(
        return_window_days=body.return_window_days,
        auto_refund_limit_cents=body.auto_refund_limit_cents,
        no_exchange_once_opened=frozenset(body.no_exchange_once_opened),
    )
    policy_file = POLICY_FOLDER / f"{store.slug}.md"
    if policy_file.exists():
        problems = policy_mismatches(policy_file.read_text(encoding="utf-8"), wanted)
        if problems:
            raise HTTPException(
                422,
                "Your policy text says otherwise, so customers would be told one thing and "
                "get another. Change the policy first. " + "; ".join(problems) + ".",
            )
    store.return_window_days = body.return_window_days
    store.auto_refund_limit_cents = body.auto_refund_limit_cents
    store.no_exchange_once_opened = sorted(set(body.no_exchange_once_opened))
    await session.commit()
    return _settings(store)


@router.get("/managers")
async def list_managers(manager: CurrentManager, session: Session) -> list[ManagerOut]:
    found = await session.scalars(
        select(User)
        .where(User.store_id == manager.store_id, User.role == Role.MANAGER)
        .order_by(User.name)
    )
    return [
        ManagerOut(email=user.email, name=user.name, joined=user.clerk_user_id is not None)
        for user in found
    ]


@router.post("/managers", status_code=201)
async def invite_manager(body: ManagerIn, manager: CurrentManager, session: Session) -> ManagerOut:
    """The new manager signs in with this email to join. Nobody else can claim the account."""
    taken = await session.scalar(
        select(func.count()).where(
            User.store_id == manager.store_id, func.lower(User.email) == body.email.lower()
        )
    )
    if taken:
        raise HTTPException(409, "Someone in your store already uses this email")
    # Only these columns: the app may not set who signed in, so no account can be claimed here.
    new = insert(User).values(
        store_id=manager.store_id, email=body.email, name=body.name, role=Role.MANAGER
    )
    try:
        await session.execute(new)
        await session.commit()
    except IntegrityError as error:  # added at the same moment by another manager
        raise HTTPException(409, "Someone in your store already uses this email") from error
    return ManagerOut(email=body.email, name=body.name, joined=False)
