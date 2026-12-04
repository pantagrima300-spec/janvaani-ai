"""PostgreSQL: also block TRUNCATE on audit_logs

Found during the first PostgreSQL run: the row-level trigger from 0001 stops UPDATE and DELETE, but TRUNCATE bypasses
row triggers and silently emptied the audit log (an empty chain then verifies as intact). SQLite has no TRUNCATE: no-op there.
Limit: a role that owns the table can still drop the trigger; run the application as a non-owner role (docs/DEPLOYMENT.md).

Revision ID: 0008
Revises: 0007
"""
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_logs "
            "FOR EACH STATEMENT EXECUTE FUNCTION audit_block_mutation()"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS audit_no_truncate ON audit_logs")
