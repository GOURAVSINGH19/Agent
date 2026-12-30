from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api import (
    approvals,
    auth,
    chat,
    metrics,
    orders,
    store_settings,
    traces,
    waiting_chats,
)
from app.api.auth import Session
from app.config import get_settings
from app.db.session import check_role_is_restricted, engine


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await check_role_is_restricted()
    yield
    await engine.dispose()


app = FastAPI(title="Support agent", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().web_origin],
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type", "X-Store"],
)
for module in (
    auth,
    orders,
    chat,
    approvals,
    traces,
    waiting_chats,
    metrics,
    store_settings,
):
    app.include_router(module.router)


@app.get("/health")
async def health(session: Session) -> dict[str, str]:
    await session.execute(text("SELECT 1"))
    return {"status": "ok"}
