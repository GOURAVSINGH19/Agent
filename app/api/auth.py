"""Development sign-in: pick a seeded user, no password. Replace with SSO before launch."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Role, User
from app.db.session import get_session

router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False)

Session = Annotated[AsyncSession, Depends(get_session)]


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    role: Role
    store_name: str


class LoginIn(BaseModel):
    user_id: int


class LoginOut(BaseModel):
    token: str
    user: UserOut


def _out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,
        store_name=user.store.name,
    )


def _dev_only() -> None:
    if get_settings().app_env == "prod":
        raise HTTPException(404)


@router.get("/dev-users", dependencies=[Depends(_dev_only)])
async def dev_users(session: Session) -> list[UserOut]:
    users = await session.scalars(select(User).order_by(User.id))
    return [_out(u) for u in users]


@router.post("/dev-login", dependencies=[Depends(_dev_only)])
async def dev_login(body: LoginIn, session: Session) -> LoginOut:
    user = await session.get(User, body.user_id)
    if user is None:
        raise HTTPException(401, "Unknown user")
    token = jwt.encode(
        {"sub": str(user.id), "exp": datetime.now(UTC) + timedelta(hours=8)},
        get_settings().jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    return LoginOut(token=token, user=_out(user))


async def current_user(
    session: Session,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    """The signed-in user. Their store_id decides which store every query may touch."""
    if credentials is None:
        raise HTTPException(401, "Sign in first")
    try:
        claims = jwt.decode(
            credentials.credentials,
            get_settings().jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]},
        )
    except jwt.InvalidTokenError as error:
        raise HTTPException(401, "Your session has expired. Sign in again.") from error
    user = await session.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(401, "Unknown user")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def current_manager(user: CurrentUser) -> User:
    if user.role != Role.MANAGER:
        raise HTTPException(403, "Only managers can do this")
    return user


CurrentManager = Annotated[User, Depends(current_manager)]
