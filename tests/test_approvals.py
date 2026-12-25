"""The approval path: a refund of the limit or more waits, a manager decides, then we pay or not."""

import asyncio

from sqlalchemy import select

from app.db.models import Approval, ApprovalStatus, ReturnStatus
from app.db.session import AdminSession
from app.tools import payments
from app.tools.returns import finish_approved_returns
from tests.test_returns import SAM, saved, submit

DANA = 3


async def waiting_approval(api, login):
    """Sam asks to return order 1007 ($50.00), which needs a manager. Gives the decision URL."""
    await submit(SAM, "1007")
    dana = await login(DANA)
    [approval] = (await api.get("/approvals", headers=dana)).json()
    return f"/approvals/{approval['id']}/decision", dana


async def last_message(api, login) -> str:
    latest = (await api.get("/conversations/latest", headers=await login(SAM))).json()
    return latest["messages"][-1]["content"]


async def test_an_approved_refund_that_fails_is_paid_later(api, login, shop, monkeypatch):
    url, dana = await waiting_approval(api, login)

    async def broken(*args, **kwargs):
        raise RuntimeError("the payment service is down")

    with monkeypatch.context() as patch:
        patch.setattr(payments, "refund", broken)
        response = await api.post(url, headers=dana, json={"decision": "approved"})
        # The decision is saved even though the payment failed.
        assert response.status_code == 200 and response.json()["status"] == "approved"
        [request] = await saved()
        assert request.status is ReturnStatus.APPROVED
        assert request.rma_id and request.stripe_refund_id is None
        assert "It has not been paid yet" in await last_message(api, login)
        assert len(shop) == 0

    assert await finish_approved_returns() == (1, 0)
    [finished] = await saved()
    assert finished.status is ReturnStatus.REFUNDED
    assert finished.rma_id == request.rma_id
    assert len(shop) == 1
    assert await finish_approved_returns() == (0, 0)


async def test_a_rejected_refund_is_never_paid(api, login, shop):
    url, dana = await waiting_approval(api, login)
    response = await api.post(url, headers=dana, json={"decision": "rejected"})
    assert response.status_code == 200 and response.json()["status"] == "rejected"

    [request] = await saved()
    assert request.status is ReturnStatus.REJECTED
    assert request.rma_id is None and request.stripe_refund_id is None
    # Neither the retry job nor a second click can turn it into a payment.
    assert await finish_approved_returns() == (0, 0)
    again = await api.post(url, headers=dana, json={"decision": "approved"})
    assert again.status_code == 409
    assert len(shop) == 0
    assert "did not approve" in await last_message(api, login)


async def test_two_clicks_at_the_same_moment_pay_once(api, login, shop):
    url, dana = await waiting_approval(api, login)
    body = {"decision": "approved"}
    first, second = await asyncio.gather(
        api.post(url, headers=dana, json=body), api.post(url, headers=dana, json=body)
    )
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    [request] = await saved()
    assert request.status is ReturnStatus.REFUNDED
    assert len(shop) == 1


async def test_the_decision_records_who_made_it(api, login, shop):
    url, dana = await waiting_approval(api, login)
    await api.post(url, headers=dana, json={"decision": "approved"})
    async with AdminSession() as session:
        approval = await session.scalar(select(Approval))
        assert approval.status is ApprovalStatus.APPROVED
        assert approval.decided_by == DANA and approval.decided_at is not None
