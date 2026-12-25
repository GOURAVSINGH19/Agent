"""Clerk sign-in and row-level security"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Every table with a store_id column.
STORE_TABLES = (
    "users",
    "orders",
    "order_items",
    "conversations",
    "messages",
    "return_requests",
    "approvals",
    "policy_chunks",
)

GRANTS = {
    "SELECT": ("stores", "users", "orders", "order_items", "policy_chunks"),
    "SELECT, INSERT, UPDATE": ("conversations", "messages", "return_requests", "approvals"),
    "UPDATE (clerk_user_id)": ("users",),
}

FUNCTIONS = ("store_id_for_slug(text)", "all_store_ids()")


def upgrade() -> None:
    op.add_column("users", sa.Column("clerk_user_id", sa.String(length=255), nullable=True))
    op.create_unique_constraint(
        "users_store_id_clerk_user_id_key", "users", ["store_id", "clerk_user_id"]
    )

    # A role belongs to the whole server, so it may exist already. app.db.roles lets it sign in.
    op.execute(
        """
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'support_app') THEN
                CREATE ROLE support_app NOLOGIN;
            END IF;
        END $$
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO support_app")
    for rights, tables in GRANTS.items():
        for table in tables:
            op.execute(f"GRANT {rights} ON {table} TO support_app")
    op.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO support_app")

    # With no store set, this is NULL, which matches no row.
    op.execute(
        """
        CREATE FUNCTION current_store_id() RETURNS integer LANGUAGE sql STABLE
        AS $$ SELECT NULLIF(current_setting('app.store_id', true), '')::integer $$
        """
    )
    for table, column in [("stores", "id"), *((t, "store_id") for t in STORE_TABLES)]:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY own_store ON {table} TO support_app"
            f" USING ({column} = current_store_id())"
            f" WITH CHECK ({column} = current_store_id())"
        )

    # The two questions that must be answered before a store is set. They run as the owner
    # and give away ids only.
    op.execute(
        """
        CREATE FUNCTION store_id_for_slug(wanted text) RETURNS integer
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$ SELECT id FROM stores WHERE slug = wanted $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION all_store_ids() RETURNS SETOF integer
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$ SELECT id FROM stores ORDER BY id $$
        """
    )
    for function in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {function} TO support_app")


def downgrade() -> None:
    for table in ("stores", *STORE_TABLES):
        op.execute(f"DROP POLICY own_store ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    for function in (*FUNCTIONS, "current_store_id()"):
        op.execute(f"DROP FUNCTION {function}")
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM support_app")
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM support_app")
    op.execute("REVOKE USAGE ON SCHEMA public FROM support_app")
    op.drop_constraint("users_store_id_clerk_user_id_key", "users")
    op.drop_column("users", "clerk_user_id")
