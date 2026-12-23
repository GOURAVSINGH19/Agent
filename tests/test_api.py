from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.models import (
    Approval,
    ApprovalStatus,
    Conversation,
    Message,
    Order,
    OrderItem,
    PolicyChunk,
    ReturnRequest,
    ReturnStatus,
    Sender,
    Store,
)
from app.db.session import SessionLocal
from app.policy.rules import StorePolicy

# Ids from mock_store/data.py. Maya shops at both stores with the same email.
MAYA, SAM, DANA = 1, 2, 3
PINE_MAYA, OMAR = 4, 5
HARBOR, PINE = 1, 2


async def test_health(api):
    assert (await api.get("/health")).json() == {"status": "ok"}


async def test_sign_in_is_required(api):
    assert (await api.get("/orders")).status_code == 401
    bad = {"Authorization": "Bearer not-a-token"}
    assert (await api.get("/orders", headers=bad)).status_code == 401


async def test_customers_only_see_their_own_orders(api, login):
    maya = await login(MAYA)
    orders = (await api.get("/orders", headers=maya)).json()
    assert {o["number"] for o in orders} == {"1001", "1002", "1003", "1004"}
    assert (await api.get("/orders/1001", headers=maya)).status_code == 200
    assert (await api.get("/orders/1006", headers=maya)).status_code == 404


async def test_the_same_order_number_is_separate_in_each_store(api, login):
    harbor, pine = await login(MAYA), await login(PINE_MAYA)
    harbor_order = (await api.get("/orders/1001", headers=harbor)).json()
    pine_order = (await api.get("/orders/1001", headers=pine)).json()
    assert harbor_order["items"][0]["name"] == "Cotton T-shirt"
    assert pine_order["items"][0]["name"] == "Rain jacket"

    # The same person, signed in at the other store, cannot reach across.
    assert (await api.get("/orders/1002", headers=pine)).status_code == 404
    assert (await api.get("/orders/2002", headers=harbor)).status_code == 404
    listed = (await api.get("/orders", headers=pine)).json()
    assert {o["number"] for o in listed} == {"1001", "2002"}


async def test_chats_cannot_be_opened_from_another_store(api, login):
    harbor, pine = await login(MAYA), await login(PINE_MAYA)
    chat = (await api.post("/conversations", headers=harbor)).json()["id"]
    url = f"/conversations/{chat}/messages"
    assert (await api.post(url, headers=pine, json={"content": "hi"})).status_code == 404


@pytest.mark.parametrize(
    "row",
    [
        Order(store_id=PINE, number="x", user_id=MAYA, purchased_at=datetime.now(UTC)),
        OrderItem(store_id=PINE, order_id=1, name="x", category="x", price_cents=1),
        Conversation(store_id=PINE, user_id=MAYA),
        ReturnRequest(
            store_id=PINE,
            order_item_id=1,
            reason="x",
            refund_cents=1,
            status=ReturnStatus.APPROVED,
        ),
    ],
    ids=lambda row: type(row).__name__,
)
async def test_the_database_refuses_links_between_stores(database, row):
    """Even if a query forgets the store filter, a mixed row cannot be saved."""
    async with SessionLocal() as session:
        session.add(row)
        with pytest.raises(IntegrityError, match="ForeignKeyViolation"):
            await session.flush()


async def test_store_policy_is_loaded_from_the_database(database):
    async with SessionLocal() as session:
        harbor = await session.get_one(Store, HARBOR)
        pine = await session.get_one(Store, PINE)
    assert harbor.policy == StorePolicy()
    assert pine.policy == StorePolicy(return_window_days=14, auto_refund_limit_cents=100_00)


async def test_chat_streams_a_reply_and_saves_both_messages(api, login):
    maya, sam = await login(MAYA), await login(SAM)
    chat = (await api.post("/conversations", headers=maya)).json()["id"]
    url = f"/conversations/{chat}/messages"

    response = await api.post(url, headers=maya, json={"content": "Where is my order 1004?"})
    assert response.status_code == 200 and response.text

    async with SessionLocal() as session:
        saved = (
            await session.scalars(
                select(Message).where(Message.conversation_id == chat).order_by(Message.id)
            )
        ).all()
    assert [m.sender for m in saved] == [Sender.CUSTOMER, Sender.AGENT]
    assert saved[1].content == response.text.strip()

    assert (await api.post(url, headers=sam, json={"content": "hi"})).status_code == 404


async def test_approvals_are_for_managers_and_decided_once(api, login):
    async with SessionLocal() as session:
        request = ReturnRequest(
            store_id=HARBOR,
            order_item_id=2,
            reason="Not for me",
            refund_cents=12000,
            status=ReturnStatus.PENDING_APPROVAL,
        )
        session.add(request)
        await session.flush()
        approval = Approval(store_id=HARBOR, return_request_id=request.id)
        session.add(approval)
        await session.commit()

    maya, dana, omar = await login(MAYA), await login(DANA), await login(OMAR)
    assert (await api.get("/approvals", headers=maya)).status_code == 403
    assert (await api.get("/approvals", headers=omar)).json() == []

    pending = (await api.get("/approvals", headers=dana)).json()
    assert [(a["order_number"], a["refund_cents"]) for a in pending] == [("1002", 12000)]

    url = f"/approvals/{approval.id}/decision"
    body = {"decision": "approved"}
    assert (await api.post(url, headers=maya, json=body)).status_code == 403
    # A manager of another store can neither see nor decide it.
    assert (await api.post(url, headers=omar, json=body)).status_code == 404
    first = await api.post(url, headers=dana, json=body)
    assert first.status_code == 200 and first.json()["status"] == "approved"
    assert (await api.post(url, headers=dana, json=body)).status_code == 409
    assert (await api.get("/approvals", headers=dana)).json() == []

    async with SessionLocal() as session:
        assert (await session.get_one(ReturnRequest, request.id)).status == ReturnStatus.APPROVED
        assert (await session.get_one(Approval, approval.id)).status == ApprovalStatus.APPROVED


async def test_policy_embeddings_can_be_searched(database):
    def vector(position: int) -> list[float]:
        return [1.0 if i == position else 0.0 for i in range(384)]

    async with SessionLocal() as session:
        session.add_all(
            [
                PolicyChunk(store_id=HARBOR, heading="Returns", content="a", embedding=vector(0)),
                PolicyChunk(store_id=HARBOR, heading="Exchanges", content="b", embedding=vector(1)),
            ]
        )
        await session.flush()
        nearest = await session.scalar(
            select(PolicyChunk).order_by(PolicyChunk.embedding.cosine_distance(vector(1))).limit(1)
        )
        assert nearest.heading == "Exchanges"
        await session.rollback()
