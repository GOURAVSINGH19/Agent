"""Store API: orders, returns and exchanges. Points at the mock store for now."""

from typing import Literal

import httpx

from app.config import get_settings


def client(store_slug: str) -> httpx.AsyncClient:
    """A client tied to one store, so a call cannot reach another store by mistake."""
    return httpx.AsyncClient(base_url=f"{get_settings().mock_store_url}/{store_slug}", timeout=10)


async def get_order(http: httpx.AsyncClient, number: str) -> dict:
    response = await http.get(f"/orders/{number}")
    response.raise_for_status()
    return response.json()


async def create_authorization(
    http: httpx.AsyncClient,
    *,
    order_number: str,
    item_id: int,
    kind: Literal["return", "exchange"],
    idempotency_key: str,
) -> str:
    """Create an RMA and return its id."""
    response = await http.post(
        "/authorizations",
        json={"order_number": order_number, "item_id": item_id, "kind": kind},
        headers={"Idempotency-Key": idempotency_key},
    )
    response.raise_for_status()
    return response.json()["rma_id"]
