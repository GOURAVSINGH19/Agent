"""managers change their store's limits and add other managers"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

STORE_COLUMNS = "return_window_days, auto_refund_limit_cents, no_exchange_once_opened"
USER_COLUMNS = "store_id, email, name, role"


def upgrade() -> None:
    op.execute(f"GRANT UPDATE ({STORE_COLUMNS}) ON stores TO support_app")
    op.execute(f"GRANT INSERT ({USER_COLUMNS}) ON users TO support_app")
    op.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO support_app")


def downgrade() -> None:
    op.execute(f"REVOKE INSERT ({USER_COLUMNS}) ON users FROM support_app")
    op.execute(f"REVOKE UPDATE ({STORE_COLUMNS}) ON stores FROM support_app")
