"""reply outcomes and tools, and chat ratings"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reply_traces", sa.Column("outcome", sa.String(length=32), nullable=True))
    op.add_column(
        "reply_traces",
        sa.Column(
            "tools",
            postgresql.ARRAY(sa.String(length=50)),
            server_default="{}",
            nullable=False,
        ),
    )
    op.add_column("conversations", sa.Column("rating", sa.SmallInteger(), nullable=True))
    op.add_column("conversations", sa.Column("rated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "conversations_rating_1_to_5", "conversations", "rating BETWEEN 1 AND 5"
    )


def downgrade() -> None:
    op.drop_constraint("conversations_rating_1_to_5", "conversations")
    op.drop_column("conversations", "rated_at")
    op.drop_column("conversations", "rating")
    op.drop_column("reply_traces", "tools")
    op.drop_column("reply_traces", "outcome")
