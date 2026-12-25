"""Managers approve or reject refunds at or above their own store's limit."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, update

from app.api.auth import CurrentManager, Session
from app.db.models import Approval, ApprovalStatus, ReturnRequest, ReturnStatus
from app.tools.returns import after_decision

router = APIRouter(prefix="/approvals", tags=["approvals"])


class ApprovalOut(BaseModel):
    id: uuid.UUID
    status: ApprovalStatus
    order_number: str
    item_name: str
    refund_cents: int
    reason: str
    created_at: datetime


class DecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]


def _out(approval: Approval) -> ApprovalOut:
    request = approval.return_request
    return ApprovalOut(
        id=approval.id,
        status=approval.status,
        order_number=request.item.order.number,
        item_name=request.item.name,
        refund_cents=request.refund_cents,
        reason=request.reason,
        created_at=approval.created_at,
    )


@router.get("")
async def list_pending(manager: CurrentManager, session: Session) -> list[ApprovalOut]:
    approvals = await session.scalars(
        select(Approval)
        .where(Approval.store_id == manager.store_id, Approval.status == ApprovalStatus.PENDING)
        .order_by(Approval.created_at)
    )
    return [_out(a) for a in approvals]


@router.post("/{approval_id}/decision")
async def decide(
    approval_id: uuid.UUID, body: DecisionIn, manager: CurrentManager, session: Session
) -> ApprovalOut:
    """Record the decision, then pay after a yes and tell the customer."""
    mine = (Approval.id == approval_id, Approval.store_id == manager.store_id)
    # The status check is part of the update, so two managers cannot both decide.
    return_request_id = await session.scalar(
        update(Approval)
        .where(*mine, Approval.status == ApprovalStatus.PENDING)
        .values(
            status=ApprovalStatus(body.decision),
            decided_by=manager.id,
            decided_at=datetime.now(UTC),
        )
        .returning(Approval.return_request_id)
    )
    if return_request_id is None:
        if await session.scalar(select(Approval.id).where(*mine)) is None:
            raise HTTPException(404, "Approval not found")
        raise HTTPException(409, "This refund was already decided")
    await session.execute(
        update(ReturnRequest)
        .where(ReturnRequest.id == return_request_id)
        .values(status=ReturnStatus(body.decision))
    )
    await session.commit()
    await after_decision(return_request_id, manager.store_id)
    return _out(await session.get_one(Approval, approval_id))
