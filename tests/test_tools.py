import httpx
import pytest
from pydantic import SecretStr

from app.config import get_settings
from app.db.models import Order
from app.tools import payments, shipping, store
from evals.cases import load_cases
from mock_store.data import STORES, USERS
from mock_store.main import app as mock_app


@pytest.fixture
async def http():
    transport = httpx.ASGITransport(app=mock_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://store/harbor") as client:
        yield client


@pytest.fixture
async def pine_http():
    transport = httpx.ASGITransport(app=mock_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://store/pine") as client:
        yield client


async def test_order_and_shipping_lookup(http):
    order = await store.get_order(http, "1004")
    assert order["items"][0]["name"] == "Running shoes"
    assert await shipping.get_shipment_status(http, order["tracking_number"]) == "in_transit"


async def test_each_store_has_its_own_orders(http, pine_http):
    harbor, pine = await store.get_order(http, "1001"), await store.get_order(pine_http, "1001")
    assert harbor["items"][0]["name"] == "Cotton T-shirt"
    assert pine["items"][0]["name"] == "Rain jacket"


async def test_client_is_tied_to_one_store():
    async with store.client("pine") as client:
        assert str(client.build_request("GET", "/orders/1001").url).endswith("/pine/orders/1001")


async def test_unknown_order_raises(http):
    with pytest.raises(httpx.HTTPStatusError):
        await store.get_order(http, "9999")


async def test_retrying_an_rma_returns_the_same_one(http):
    async def create(item: int, order: str, key: str) -> str:
        return await store.create_authorization(
            http, order_number=order, item_id=item, kind="return", idempotency_key=key
        )

    first = await create(1, "1001", "a")
    assert await create(1, "1001", "a") == first
    assert await create(2, "1002", "b") != first


@pytest.mark.parametrize("key", [None, "sk_live_example"])
async def test_refunds_refuse_missing_or_live_stripe_keys(monkeypatch, key):
    monkeypatch.setattr(get_settings(), "payments", "stripe")
    monkeypatch.setattr(get_settings(), "stripe_secret_key", key and SecretStr(key))
    order = Order(number="1001", payment_intent_id="pi_x")
    with pytest.raises(RuntimeError, match="Stripe"):
        await payments.refund(None, order, amount_cents=100, idempotency_key="k")


def test_eval_cases_are_valid():
    cases = load_cases()
    assert len({c.id for c in cases}) == len(cases)
    slugs = {s["id"]: s["slug"] for s in STORES}
    known = {(slugs[u["store_id"]], u["email"]) for u in USERS}
    assert {(c.store, c.user) for c in cases} <= known
