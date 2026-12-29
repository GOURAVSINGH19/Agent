"""a monthly model token limit for each store"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "stores",
        sa.Column(
            "monthly_token_limit",
            sa.Integer(),
            server_default=sa.text("5000000"),
            nullable=False,
        ),
    )
    # Speeds up the sum of a store's tokens this month, checked before each reply.
    op.create_index(
        "ix_reply_traces_store_id_created_at", "reply_traces", ["store_id", "created_at"]
    )
    # Speeds up counting a customer's recent messages for the rate limit.
    op.create_index("ix_messages_created_at", "messages", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_messages_created_at", "messages")
    op.drop_index("ix_reply_traces_store_id_created_at", "reply_traces")
    op.drop_column("stores", "monthly_token_limit")
