"""Sign-in is done by Clerk. This decides which user of which store the person is.

The page names the store in the X-Store header. That only picks among the accounts this
person has: without one at that store, the request is refused.
"""

import logging
from typing import Annotated

import httpx
import jwt
from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import clerk
from app.db.models import Role, User
from app.db.session import get_session, use_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False)

Session = Annotated[AsyncSession, Depends(get_session)]

NO_ACCOUNT = "There is no account for you at this store"


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    role: Role
    store_name: str


async def current_user(
    session: Session,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    x_store: Annotated[str, Header(max_length=64)] = "",
) -> User:
    """The signed-in user. From here on, the session can only reach their store's rows."""
    if credentials is None:
        raise HTTPException(401, "Sign in first")
    try:
        clerk_user_id = await clerk.verify_token(credentials.credentials)
    except jwt.PyJWKClientConnectionError as error:
        raise HTTPException(503, "Sign-in is not available right now") from error
    except jwt.PyJWTError as error:
        raise HTTPException(401, "Your session has expired. Sign in again.") from error

    store_id = await session.scalar(select(func.store_id_for_slug(x_store)))
    if store_id is None:
        raise HTTPException(403, NO_ACCOUNT)
    await use_store(session, store_id)

    mine = select(User).where(User.store_id == store_id, User.clerk_user_id == clerk_user_id)
    user = await session.scalar(mine) or await _link(session, store_id, clerk_user_id)
    if user is None:
        raise HTTPException(403, NO_ACCOUNT)
    return user


async def _link(session: AsyncSession, store_id: int, clerk_user_id: str) -> User | None:
    """First sign-in: claim the store's account that has this person's verified email."""
    try:
        email = await clerk.verified_email(clerk_user_id)
    except httpx.HTTPError as error:
        logger.exception("Clerk did not answer")
        raise HTTPException(503, "Sign-in is not available right now") from error
    if email is None:
        return None
    # An account that is already linked is never taken over, and the check is part of the update.
    await session.execute(
        update(User)
        .where(
            User.store_id == store_id,
            func.lower(User.email) == email.lower(),
            User.clerk_user_id.is_(None),
        )
        .values(clerk_user_id=clerk_user_id)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return await session.scalar(
        select(User).where(User.store_id == store_id, User.clerk_user_id == clerk_user_id)
    )


CurrentUser = Annotated[User, Depends(current_user)]


async def current_manager(user: CurrentUser) -> User:
    if user.role != Role.MANAGER:
        raise HTTPException(403, "Only managers can do this")
    return user


CurrentManager = Annotated[User, Depends(current_manager)]


@router.get("/me")
async def me(user: CurrentUser) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,
        store_name=user.store.name,
    )
