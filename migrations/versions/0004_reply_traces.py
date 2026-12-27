"""a trace of each reply"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reply_traces",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "route",
            sa.Enum(
                "return",
                "exchange",
                "order_status",
                "question",
                "human",
                name="route",
                native_enum=False,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("model_calls", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("first_text_ms", sa.Integer(), nullable=True),
        sa.Column("answer_ms", sa.Integer(), nullable=True),
        sa.Column("total_ms", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["store_id", "conversation_id"], ["conversations.store_id", "conversations.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_reply_traces_conversation_id", "reply_traces", ["conversation_id"])
    op.create_index("ix_reply_traces_created_at", "reply_traces", ["created_at"])

    # The API adds traces and never changes them.
    op.execute("GRANT SELECT, INSERT ON reply_traces TO support_app")
    op.execute("ALTER TABLE reply_traces ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY own_store ON reply_traces TO support_app"
        " USING (store_id = current_store_id())"
        " WITH CHECK (store_id = current_store_id())"
    )


def downgrade() -> None:
    op.drop_table("reply_traces")
