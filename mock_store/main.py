"""Stands in for Shopify (orders, returns, exchanges) and a 3PL (shipping status).

Each store has its own path, as each real shop has its own address. State lives in memory
and resets on restart.
"""

from itertools import count
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from mock_store.data import DEMO_ORDERS, ORDERS, STORES, items, purchased_at

app = FastAPI(title="Mock store and shipping API")

_slugs = {s["id"]: s["slug"] for s in STORES}
_orders = {(_slugs[o["store_id"]], o["number"]): o for o in [*ORDERS, *DEMO_ORDERS]}
_by_tracking = {
    (_slugs[o["store_id"]], o["tracking"]): o for o in [*ORDERS, *DEMO_ORDERS] if o["tracking"]
}
_authorizations: dict[tuple[str, str], dict] = {}
refunds: dict[tuple[str, str], dict] = {}
_numbers = count(1)


class AuthorizationRequest(BaseModel):
    order_number: str
    item_id: int
    kind: Literal["return", "exchange"]


class RefundRequest(BaseModel):
    order_number: str
    amount_cents: int


@app.get("/{store}/orders/{number}")
def get_order(store: str, number: str) -> dict:
    order = _orders.get((store, number))
    if order is None:
        raise HTTPException(404, "Order not found")
    return {
        "number": order["number"],
        "purchased_at": purchased_at(order),
        "tracking_number": order["tracking"],
        "items": items(order),
    }


@app.post("/{store}/authorizations", status_code=201)
def create_authorization(
    store: str, body: AuthorizationRequest, idempotency_key: str = Header()
) -> dict:
    """Create an RMA. Repeating the same key returns the first result."""
    key = (store, idempotency_key)
    if key in _authorizations:
        return _authorizations[key]
    order = _orders.get((store, body.order_number))
    if order is None or body.item_id not in {item["id"] for item in items(order)}:
        raise HTTPException(404, "Order item not found")
    result = {"rma_id": f"RMA-{next(_numbers):05d}", **body.model_dump()}
    _authorizations[key] = result
    return result


@app.post("/{store}/refunds", status_code=201)
def create_refund(store: str, body: RefundRequest, idempotency_key: str = Header()) -> dict:
    """Pretend to pay money back. Repeating the same key returns the first result."""
    key = (store, idempotency_key)
    if key in refunds:
        return refunds[key]
    order = _orders.get((store, body.order_number))
    if order is None:
        raise HTTPException(404, "Order not found")
    if not 0 < body.amount_cents <= max(item["price_cents"] for item in items(order)):
        raise HTTPException(400, "The amount does not fit the order")
    result = {"refund_id": f"mock_refund_{len(refunds) + 1}", **body.model_dump()}
    refunds[key] = result
    return result


@app.get("/{store}/shipments/{tracking_number}")
def get_shipment(store: str, tracking_number: str) -> dict:
    order = _by_tracking.get((store, tracking_number))
    if order is None:
        raise HTTPException(404, "Shipment not found")
    return {"tracking_number": tracking_number, "status": order["shipping"]}
