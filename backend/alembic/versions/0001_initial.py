"""initial: districts, users, audit_logs (+ immutability triggers, 13 districts)

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op

from app.models.audit import immutability_ddl

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# The 13 districts of Uttarakhand.
DISTRICTS = [
    ("ALM", "Almora"), ("BAG", "Bageshwar"), ("CHM", "Chamoli"), ("CHP", "Champawat"),
    ("DDN", "Dehradun"), ("HRD", "Haridwar"), ("NTL", "Nainital"), ("PAU", "Pauri Garhwal"),
    ("PTH", "Pithoragarh"), ("RDP", "Rudraprayag"), ("TEH", "Tehri Garhwal"),
    ("USN", "Udham Singh Nagar"), ("UTK", "Uttarkashi"),
]


def upgrade() -> None:
    districts = op.create_table(
        "districts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.String(16), nullable=False, unique=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("role", sa.Enum("pr_analyst", "section_officer", "director_iprd", name="role"), nullable=False),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id"), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(100)),
        sa.Column("entity_id", sa.String(100)),
        sa.Column("ip_address", sa.String(64)),
        sa.Column("details", sa.JSON),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False, unique=True),
    )
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    for stmt in immutability_ddl(op.get_bind().dialect.name):
        op.execute(stmt)
    op.bulk_insert(districts, [{"code": c, "name": n} for c, n in DISTRICTS])


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS audit_no_mutation ON audit_logs")
        op.execute("DROP FUNCTION IF EXISTS audit_block_mutation()")
    else:
        op.execute("DROP TRIGGER IF EXISTS audit_no_update")
        op.execute("DROP TRIGGER IF EXISTS audit_no_delete")
    op.drop_table("audit_logs")
    op.drop_table("users")
    if dialect == "postgresql":  # enum type outlives its table on Postgres
        op.execute("DROP TYPE IF EXISTS role")
    op.drop_table("districts")
