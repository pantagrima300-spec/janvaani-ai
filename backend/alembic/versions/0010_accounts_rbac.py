"""accounts and RBAC: five roles, department link, verification, session version, one-time password tokens

Role mapping applied to existing rows: director_iprd -> super_admin, section_officer -> department_admin, pr_analyst -> analyst.
Existing accounts are marked verified as of their creation date so that nobody is locked out on upgrade; this records that they existed,
not that anyone re-checked their identity. Re-verify real accounts after upgrading (docs/DEPLOYMENT.md).

Revision ID: 0010
Revises: 0009
"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

UP = {"director_iprd": "super_admin", "section_officer": "department_admin", "pr_analyst": "analyst"}
DOWN = {"super_admin": "director_iprd", "department_admin": "section_officer",
        "official": "pr_analyst", "analyst": "pr_analyst", "reviewer": "pr_analyst"}


def _remap(mapping: dict[str, str]) -> None:
    for old, new in mapping.items():
        op.execute(sa.text("UPDATE users SET role = :new WHERE role = :old").bindparams(new=new, old=old))


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    op.add_column("users", sa.Column("department_id", sa.Integer, nullable=True))
    op.add_column("users", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("verified_by", sa.Integer, nullable=True))
    op.add_column("users", sa.Column("token_version", sa.Integer, nullable=False, server_default="0"))
    op.add_column("users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("created_by", sa.Integer, nullable=True))
    if dialect == "postgresql":
        op.create_foreign_key("fk_users_department", "users", "departments", ["department_id"], ["id"])
        op.create_foreign_key("fk_users_verified_by", "users", "users", ["verified_by"], ["id"])
        op.create_foreign_key("fk_users_created_by", "users", "users", ["created_by"], ["id"])
        op.execute("ALTER TABLE users ALTER COLUMN role TYPE VARCHAR(32) USING role::text")
        op.execute("DROP TYPE role")
    _remap(UP)
    op.execute("UPDATE users SET verified_at = created_at")
    op.create_table(
        "password_tokens",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("issued_by", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_password_tokens_user_id", "password_tokens", ["user_id"])


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    op.drop_table("password_tokens")
    _remap(DOWN)
    if dialect == "postgresql":
        op.execute("CREATE TYPE role AS ENUM ('pr_analyst', 'section_officer', 'director_iprd')")
        op.execute("ALTER TABLE users ALTER COLUMN role TYPE role USING role::role")
        for fk in ("fk_users_created_by", "fk_users_verified_by", "fk_users_department"):
            op.drop_constraint(fk, "users", type_="foreignkey")
    with op.batch_alter_table("users") as b:
        for col in ("created_by", "last_login_at", "password_changed_at", "token_version", "verified_by", "verified_at", "department_id"):
            b.drop_column(col)
