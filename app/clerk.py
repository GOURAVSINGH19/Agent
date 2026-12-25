"""What we ask Clerk: is this session token real, and which email has this person proven?"""

import asyncio
from functools import lru_cache
from typing import Any

import httpx
import jwt

from app.config import get_settings

API_URL = "https://api.clerk.com/v1"


@lru_cache
def _keys(issuer: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{issuer}/.well-known/jwks.json", cache_keys=True, timeout=10)


def signing_key(token: str) -> Any:
    """The public key that Clerk signed this token with."""
    return _keys(get_settings().clerk_issuer).get_signing_key_from_jwt(token).key


async def verify_token(token: str) -> str:
    """Return the Clerk user id of a valid session token, or raise jwt.PyJWTError."""
    settings = get_settings()
    if not settings.clerk_issuer:
        raise RuntimeError("Set CLERK_ISSUER to use sign-in")
    # Fetching a key can take a network call, so it runs beside the server.
    key = await asyncio.to_thread(signing_key, token)
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256"],
        issuer=settings.clerk_issuer,
        leeway=5,
        options={"require": ["sub", "exp", "nbf", "iss"]},
    )
    # azp names the site the token was made for. Another site's token is not accepted.
    if claims.get("azp", settings.web_origin) != settings.web_origin:
        raise jwt.InvalidTokenError("The token was made for another site")
    return claims["sub"]


async def verified_email(clerk_user_id: str) -> str | None:
    """The person's primary email, but only if Clerk has verified that it is theirs."""
    key = get_settings().clerk_secret_key
    if key is None:
        raise RuntimeError("Set CLERK_SECRET_KEY to use sign-in")
    async with httpx.AsyncClient(timeout=10) as http:
        response = await http.get(
            f"{API_URL}/users/{clerk_user_id}",
            headers={"Authorization": f"Bearer {key.get_secret_value()}"},
        )
    response.raise_for_status()
    user = response.json()
    for email in user["email_addresses"]:
        if email["id"] == user["primary_email_address_id"]:
            verification = email.get("verification") or {}
            return email["email_address"] if verification.get("status") == "verified" else None
    return None
