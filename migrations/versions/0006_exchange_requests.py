"""exchange requests"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "exchange_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("order_item_id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("wanted", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("rma_id", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "order_item_id"], ["order_items.store_id", "order_items.id"]
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "conversation_id"], ["conversations.store_id", "conversations.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_item_id"),
        sa.UniqueConstraint("store_id", "id"),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON exchange_requests TO support_app")
    op.execute("ALTER TABLE exchange_requests ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY own_store ON exchange_requests TO support_app"
        " USING (store_id = current_store_id())"
        " WITH CHECK (store_id = current_store_id())"
    )


def downgrade() -> None:
    op.drop_table("exchange_requests")
