"""Store settings, manager invites, the policy check and late Stripe retries."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.db.models import Order, Store, User
from app.db.session import AdminSession
from app.policy.check import policy_mismatches
from app.policy.files import POLICY_FOLDER
from app.policy.rules import StorePolicy
from app.tools import payments

MAYA, DANA, OMAR = 1, 3, 5
HARBOR = {"return_window_days": 30, "auto_refund_limit_cents": 50_00}


def test_the_shipped_policies_agree_with_their_limits():
    harbor = (POLICY_FOLDER / "harbor.md").read_text(encoding="utf-8")
    pine = (POLICY_FOLDER / "pine.md").read_text(encoding="utf-8")
    assert policy_mismatches(harbor, StorePolicy(30, 50_00)) == []
    assert policy_mismatches(pine, StorePolicy(14, 100_00)) == []


def test_a_policy_that_promises_other_limits_is_caught():
    text = "## Returns\nWithin 30 days.\n\n## Refunds\nRefunds under $50 are automatic.\n"
    assert policy_mismatches(text, StorePolicy(14, 50_00)) == [
        '"Returns" says 30 days, but the return window is 14 days'
    ]
    assert policy_mismatches(text, StorePolicy(30, 75_00)) == [
        '"Refunds" says $50.00, but automatic refunds go up to $75.00'
    ]


def test_other_parts_may_name_other_numbers():
    text = "## Returns\nWithin 30 days.\n\n## Return shipping\nPost it within 7 days.\n"
    assert policy_mismatches(text, StorePolicy(30, 50_00)) == []


@pytest.fixture
async def harbor_limits():
    """Puts Harbor's limits back after the test."""
    yield
    async with AdminSession() as session:
        store = await session.scalar(select(Store).where(Store.slug == "harbor"))
        store.return_window_days = HARBOR["return_window_days"]
        store.auto_refund_limit_cents = HARBOR["auto_refund_limit_cents"]
        store.no_exchange_once_opened = ["food"]
        await session.commit()


async def test_managers_read_and_change_their_settings(api, login, harbor_limits):
    dana = await login(DANA)
    found = (await api.get("/store/settings", headers=dana)).json()
    assert found == {**HARBOR, "name": found["name"], "no_exchange_once_opened": ["food"]}

    changed = {**HARBOR, "no_exchange_once_opened": ["food", "electronics"]}
    response = await api.put("/store/settings", headers=dana, json=changed)
    assert response.status_code == 200
    assert response.json()["no_exchange_once_opened"] == ["electronics", "food"]


async def test_settings_that_disagree_with_the_policy_are_refused(api, login, harbor_limits):
    dana = await login(DANA)
    wanted = {**HARBOR, "return_window_days": 14, "no_exchange_once_opened": ["food"]}
    response = await api.put("/store/settings", headers=dana, json=wanted)
    assert response.status_code == 422
    assert "30 days" in response.json()["detail"]
    found = (await api.get("/store/settings", headers=dana)).json()
    assert found["return_window_days"] == 30


async def test_customers_cannot_change_settings(api, login):
    maya = await login(MAYA)
    assert (await api.get("/store/settings", headers=maya)).status_code == 403
    body = {**HARBOR, "no_exchange_once_opened": []}
    assert (await api.put("/store/settings", headers=maya, json=body)).status_code == 403


async def test_a_manager_invites_another(api, login):
    email = "new.manager@harbor.test"
    dana = await login(DANA)
    try:
        body = {"email": email, "name": "New Manager"}
        response = await api.post("/store/managers", headers=dana, json=body)
        assert response.status_code == 201
        assert response.json() == {"email": email, "name": "New Manager", "joined": False}
        again = await api.post(
            "/store/managers", headers=dana, json={**body, "email": email.upper()}
        )
        assert again.status_code == 409

        managers = (await api.get("/store/managers", headers=dana)).json()
        assert {"email": email, "name": "New Manager", "joined": False} in managers
        # Only Harbor's managers are listed.
        omar = (await api.get("/store/managers", headers=await login(OMAR))).json()
        assert email not in {m["email"] for m in omar}

        bad = await api.post("/store/managers", headers=dana, json={**body, "email": "nope"})
        assert bad.status_code == 422
    finally:
        async with AdminSession() as session:
            await session.execute(delete(User).where(User.email == email))
            await session.commit()


class FakeRefunds:
    def __init__(self, existing):
        self.existing = existing
        self.created = 0

    async def list_async(self, params):
        return SimpleNamespace(data=self.existing)

    async def create_async(self, params, options):
        self.created += 1
        return SimpleNamespace(id="re_new")


@pytest.fixture
def fake_stripe(monkeypatch):
    def use(existing):
        refunds = FakeRefunds(existing)
        client = SimpleNamespace(v1=SimpleNamespace(refunds=refunds))
        monkeypatch.setattr(payments, "_stripe", lambda: client)
        monkeypatch.setattr(payments.get_settings(), "payments", "stripe")
        return refunds

    return use


ORDER = Order(number="1001", payment_intent_id="pi_x")
DAY_AGO = datetime.now(UTC) - timedelta(hours=25)
MADE = SimpleNamespace(id="re_old", metadata={"return": "key-1"}, status="succeeded")


async def test_a_late_retry_finds_the_refund_stripe_already_made(fake_stripe):
    refunds = fake_stripe([MADE])
    found = await payments.refund(
        None, ORDER, amount_cents=100, idempotency_key="key-1", first_tried_at=DAY_AGO
    )
    assert found == "re_old" and refunds.created == 0


async def test_a_late_retry_pays_when_no_refund_exists(fake_stripe):
    other = SimpleNamespace(id="re_x", metadata={"return": "key-2"}, status="succeeded")
    refunds = fake_stripe([other])
    found = await payments.refund(
        None, ORDER, amount_cents=100, idempotency_key="key-1", first_tried_at=DAY_AGO
    )
    assert found == "re_new" and refunds.created == 1


async def test_a_fresh_retry_trusts_the_idempotency_key(fake_stripe):
    refunds = fake_stripe([MADE])
    fresh = datetime.now(UTC)
    found = await payments.refund(
        None, ORDER, amount_cents=100, idempotency_key="key-1", first_tried_at=fresh
    )
    assert found == "re_new" and refunds.created == 1
