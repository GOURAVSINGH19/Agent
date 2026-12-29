"""keyword search on policy passages"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Postgres fills this column itself from the heading and text, so it can never be stale.
    # Words in the heading (weight A) count more than words in the text (weight B).
    op.execute(
        """
        ALTER TABLE policy_chunks ADD COLUMN search tsvector GENERATED ALWAYS AS (
            setweight(to_tsvector('english', heading), 'A')
            || setweight(to_tsvector('english', content), 'B')
        ) STORED
        """
    )
    op.execute("CREATE INDEX ix_policy_chunks_search ON policy_chunks USING gin (search)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_policy_chunks_search")
    op.execute("ALTER TABLE policy_chunks DROP COLUMN search")
