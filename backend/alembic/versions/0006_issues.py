"""P2: departments, district mentions on posts, canonical issues with lifecycle history

Seeded department names are a starting point and are editable data; confirm them with the departments concerned.
Existing posts get no mention data here: run `python -m app.cli reclassify-locations` after upgrading.

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

DEPARTMENTS = [
    ("IPRD", "Information & Public Relations Department"),
    ("WATER", "Drinking Water (Jal Sansthan / Jal Nigam)"),
    ("POWER", "Power / Electricity (UPCL)"),
    ("ROADS", "Roads & Public Works"),
    ("HEALTH", "Health & Family Welfare"),
    ("DISASTER", "Disaster Management"),
    ("EDU", "Education"),
    ("TRANSPORT", "Transport"),
    ("TOURISM", "Tourism"),
]


def upgrade() -> None:
    depts = op.create_table(
        "departments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.String(16), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.bulk_insert(depts, [{"code": c, "name": n, "is_active": True} for c, n in DEPARTMENTS])

    with op.batch_alter_table("posts") as b:
        b.add_column(sa.Column("mentioned_district_id", sa.Integer, sa.ForeignKey("districts.id", name="fk_posts_mentioned_district"), nullable=True))
        b.add_column(sa.Column("mention_term", sa.String(100), nullable=True))
        b.create_index("ix_posts_mentioned_district_id", ["mentioned_district_id"])

    op.create_table(
        "issues",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open", index=True),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id"), index=True),
        sa.Column("origin_topic_label", sa.String(300)),
        sa.Column("department_id", sa.Integer, sa.ForeignKey("departments.id")),
        sa.Column("suggested_department_id", sa.Integer, sa.ForeignKey("departments.id")),
        sa.Column("suggestion_basis", sa.JSON),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "issue_posts",
        sa.Column("issue_id", sa.Integer, sa.ForeignKey("issues.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("post_id", sa.Integer, sa.ForeignKey("posts.id"), primary_key=True, index=True),
        sa.Column("added_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "issue_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("issue_id", sa.Integer, sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("from_status", sa.String(16)),
        sa.Column("to_status", sa.String(16), nullable=False),
        sa.Column("comment", sa.Text),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("issue_events")
    op.drop_table("issue_posts")
    op.drop_table("issues")
    with op.batch_alter_table("posts") as b:
        b.drop_index("ix_posts_mentioned_district_id")
        b.drop_column("mention_term")
        b.drop_column("mentioned_district_id")
    op.drop_table("departments")
