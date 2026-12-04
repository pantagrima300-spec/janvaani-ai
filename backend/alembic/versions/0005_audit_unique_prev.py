"""audit chain: each entry may be the successor of only one entry

Two concurrent writers that both read the same chain head would create a fork. A unique index on prev_hash
turns that silent fork into a hard IntegrityError. On an existing database with a forked chain this migration
fails by design: that is an integrity finding to investigate, not something to paper over.

Revision ID: 0005
Revises: 0004
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("uq_audit_logs_prev_hash", "audit_logs", ["prev_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_audit_logs_prev_hash", table_name="audit_logs")
