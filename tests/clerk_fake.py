"""Stands in for Clerk: signs session tokens with a key made for this test run."""

from datetime import UTC, datetime, timedelta

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from mock_store.data import STORES, USERS

ISSUER = "https://clerk.test"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_SLUGS = {s["id"]: s["slug"] for s in STORES}


def token(clerk_user_id: str, key=KEY, **changes) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": clerk_user_id,
        "iss": ISSUER,
        "nbf": now,
        "exp": now + timedelta(minutes=5),
        "azp": "http://localhost:5173",
    }
    return jwt.encode(claims | changes, key, algorithm="RS256")


def headers(clerk_user_id: str, store: str, **changes) -> dict[str, str]:
    return {"Authorization": f"Bearer {token(clerk_user_id, **changes)}", "X-Store": store}


def account(user_id: int) -> tuple[str, str, str]:
    """The Clerk id, email and store slug that go with a seeded user."""
    user = next(u for u in USERS if u["id"] == user_id)
    return f"user_{user_id}", user["email"], _SLUGS[user["store_id"]]


# Clerk id -> verified primary email. A test can add people of its own.
EMAILS = {account(u["id"])[0]: u["email"] for u in USERS}


async def verified_email(clerk_user_id: str) -> str | None:
    return EMAILS.get(clerk_user_id)
