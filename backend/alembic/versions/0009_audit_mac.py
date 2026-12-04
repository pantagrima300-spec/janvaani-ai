"""audit chain: keyed MAC column

Adds audit_logs.mac = HMAC-SHA256(AUDIT_HMAC_KEY, entry hash). The key lives only in the backend's environment, never in
the database, so a party who can merely INSERT rows (the restricted application role) or who has database access without the
key cannot produce entries that verify. Existing rows keep mac = NULL (a "legacy" unkeyed segment): they cannot be keyed
retroactively because that would need UPDATEs, which the append-only triggers forbid, and verification states this plainly.

Plain ADD COLUMN (not batch_alter_table): on SQLite a table rebuild would silently drop the append-only triggers.

Revision ID: 0009
Revises: 0008
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("audit_logs", sa.Column("mac", sa.String(64), nullable=True))


def downgrade() -> None:
    # Drops the MACs (data loss of the keyed proof). The hash chain itself is untouched.
    op.drop_column("audit_logs", "mac")
