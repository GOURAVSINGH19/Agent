"""Relational data plus policy embeddings. All money is stored in cents.

Many stores share these tables. Every row carries its store_id, and links between tables
include it, so the database itself refuses a row that points into another store.
"""

import enum
import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    Computed,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.policy.rules import StorePolicy

EMBEDDING_DIM = 384


MONTHLY_TOKEN_LIMIT = 5_000_000


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class Role(enum.StrEnum):
    CUSTOMER = "customer"
    MANAGER = "manager"


class Route(enum.StrEnum):
    RETURN = "return"
    EXCHANGE = "exchange"
    ORDER_STATUS = "order_status"
    QUESTION = "question"
    HUMAN = "human"


class ConversationStatus(enum.StrEnum):
    ACTIVE = "active"
    WAITING_FOR_HUMAN = "waiting_for_human"
    CLOSED = "closed"


class Sender(enum.StrEnum):
    CUSTOMER = "customer"
    AGENT = "agent"
    HUMAN = "human"


class ReturnStatus(enum.StrEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REFUNDED = "refunded"
    REJECTED = "rejected"


class ApprovalStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


def _enum(cls: type[enum.StrEnum]) -> Enum:
    """Store the lowercase value as text, so adding a member needs no ALTER TYPE."""
    return Enum(cls, native_enum=False, length=32, values_callable=lambda e: [m.value for m in e])


def _same_store(column: str, parent: str) -> ForeignKeyConstraint:
    """Link to a parent row that must belong to the same store."""
    return ForeignKeyConstraint(["store_id", column], [f"{parent}.store_id", f"{parent}.id"])


class Store(Base):
    """One customer of ours: a brand with its own shoppers, managers and policy."""

    __tablename__ = "stores"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    return_window_days: Mapped[int] = mapped_column(default=30)
    auto_refund_limit_cents: Mapped[int] = mapped_column(default=50_00)
    no_exchange_once_opened: Mapped[list[str]] = mapped_column(
        ARRAY(String(50)), default=lambda: ["food"]
    )
    # Model tokens (in and out) the store's chats may use each calendar month. Past it,
    # new messages go to a person, so model costs cannot run away.
    monthly_token_limit: Mapped[int] = mapped_column(default=MONTHLY_TOKEN_LIMIT)

    @property
    def policy(self) -> StorePolicy:
        return StorePolicy(
            return_window_days=self.return_window_days,
            auto_refund_limit_cents=self.auto_refund_limit_cents,
            no_exchange_once_opened=frozenset(self.no_exchange_once_opened),
        )


class User(Base):
    __tablename__ = "users"
    # The same person can shop at two stores, so an email is unique only within one.
    __table_args__ = (
        UniqueConstraint("store_id", "email"),
        UniqueConstraint("store_id", "id"),
        UniqueConstraint("store_id", "clerk_user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"))
    email: Mapped[str] = mapped_column(String(320))
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[Role] = mapped_column(_enum(Role))
    # Set at the first sign-in.
    clerk_user_id: Mapped[str | None] = mapped_column(String(255))

    store: Mapped[Store] = relationship(lazy="joined")


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        _same_store("user_id", "users"),
        UniqueConstraint("store_id", "number"),
        UniqueConstraint("store_id", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int]
    # What the customer calls the order. Two stores can both have an order 1001.
    number: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[int] = mapped_column(index=True)
    purchased_at: Mapped[datetime]
    tracking_number: Mapped[str | None] = mapped_column(String(64))
    payment_intent_id: Mapped[str | None] = mapped_column(String(255))

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", order_by="OrderItem.id", lazy="selectin"
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (_same_store("order_id", "orders"), UniqueConstraint("store_id", "id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int]
    order_id: Mapped[int] = mapped_column(index=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(50))
    price_cents: Mapped[int]
    return_request: Mapped["ReturnRequest | None"] = relationship(
        back_populates="item", lazy="selectin"
    )
    exchange_request: Mapped["ExchangeRequest | None"] = relationship(
        back_populates="item", lazy="selectin"
    )
    order: Mapped[Order] = relationship(back_populates="items", lazy="joined")

    @property
    def return_status(self) -> ReturnStatus | None:
        return self.return_request.status if self.return_request else None


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (_same_store("user_id", "users"), UniqueConstraint("store_id", "id"))

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    store_id: Mapped[int]
    user_id: Mapped[int] = mapped_column(index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    route: Mapped[Route | None] = mapped_column(_enum(Route))
    status: Mapped[ConversationStatus] = mapped_column(
        _enum(ConversationStatus), default=ConversationStatus.ACTIVE, server_default="active"
    )
    # The customer's 1 to 5 rating of the chat (CSAT), given once.
    rating: Mapped[int | None] = mapped_column(SmallInteger)
    rated_at: Mapped[datetime | None]


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (_same_store("conversation_id", "conversations"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int]
    conversation_id: Mapped[uuid.UUID] = mapped_column(index=True)
    sender: Mapped[Sender] = mapped_column(_enum(Sender))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ReturnRequest(Base):
    __tablename__ = "return_requests"
    __table_args__ = (
        _same_store("order_item_id", "order_items"),
        _same_store("conversation_id", "conversations"),
        UniqueConstraint("store_id", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    store_id: Mapped[int]
    # Unique: an item can be returned once, however many times the request is retried.
    order_item_id: Mapped[int] = mapped_column(unique=True)
    conversation_id: Mapped[uuid.UUID | None]
    reason: Mapped[str] = mapped_column(Text)
    refund_cents: Mapped[int]
    status: Mapped[ReturnStatus] = mapped_column(_enum(ReturnStatus))
    rma_id: Mapped[str | None] = mapped_column(String(64))
    stripe_refund_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    item: Mapped[OrderItem] = relationship(back_populates="return_request", lazy="joined")

    @property
    def idempotency_key(self) -> str:
        """The same return always sends Stripe the same key, so a retry cannot pay twice."""
        return f"return-{self.id}"


class ExchangeRequest(Base):
    """An accepted exchange. A person on the store's team checks stock and sends the new item.

    No money moves, so there is no approval and no refund.
    """

    __tablename__ = "exchange_requests"
    __table_args__ = (
        _same_store("order_item_id", "order_items"),
        _same_store("conversation_id", "conversations"),
        UniqueConstraint("store_id", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    store_id: Mapped[int]
    # Unique: an item can be exchanged once, however many times the request is retried.
    order_item_id: Mapped[int] = mapped_column(unique=True)
    conversation_id: Mapped[uuid.UUID | None]
    wanted: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    rma_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    item: Mapped[OrderItem] = relationship(back_populates="exchange_request", lazy="joined")

    @property
    def idempotency_key(self) -> str:
        return f"exchange-{self.id}"


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        _same_store("return_request_id", "return_requests"),
        _same_store("decided_by", "users"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    store_id: Mapped[int] = mapped_column(index=True)
    return_request_id: Mapped[uuid.UUID] = mapped_column(unique=True)
    status: Mapped[ApprovalStatus] = mapped_column(
        _enum(ApprovalStatus), default=ApprovalStatus.PENDING
    )
    decided_by: Mapped[int | None]
    decided_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    return_request: Mapped[ReturnRequest] = relationship(lazy="joined")


class PolicyChunk(Base):
    __tablename__ = "policy_chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"), index=True)
    heading: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    # The words of the passage for keyword search. Postgres fills it in; see migration 0005.
    search: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('english', heading), 'A')"
            " || setweight(to_tsvector('english', content), 'B')",
            persisted=True,
        ),
        deferred=True,
    )


class ReplyTrace(Base):
    """How one reply was made. It holds no chat text."""

    __tablename__ = "reply_traces"
    __table_args__ = (_same_store("conversation_id", "conversations"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    store_id: Mapped[int]
    conversation_id: Mapped[uuid.UUID] = mapped_column(index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    # The router's choice, or empty if the router failed.
    route: Mapped[Route | None] = mapped_column(_enum(Route))
    # Empty if no model call was answered.
    model: Mapped[str | None] = mapped_column(String(100))
    model_calls: Mapped[int]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    # Times since the request came in. The first text is the fixed acknowledgement, and
    # the answer is what follows it.
    first_text_ms: Mapped[int | None]
    answer_ms: Mapped[int | None]
    total_ms: Mapped[int]
    # Why the chat went to a person, if something broke.
    error: Mapped[str | None] = mapped_column(Text)
    # What the reply ended with, such as refunded or declined, and the tools it used.
    outcome: Mapped[str | None] = mapped_column(String(32))
    tools: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list, server_default="{}")
