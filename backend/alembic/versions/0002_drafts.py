"""drafts and draft_revisions

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "drafts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("format", sa.Enum("press_note", "whatsapp_bulletin", "social_thread", name="draftformat"), nullable=False),
        sa.Column("language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("status", sa.Enum("draft", "pending_review", "pending_approval", "approved", "published",
                                    name="draftstatus"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id"), nullable=True),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reviewed_by", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_by", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("last_comment", sa.Text, nullable=True),
        sa.Column("sources", sa.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_drafts_status", "drafts", ["status"])
    op.create_index("ix_drafts_district_id", "drafts", ["district_id"])
    op.create_table(
        "draft_revisions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("draft_id", sa.Integer, sa.ForeignKey("drafts.id"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("diff", sa.Text, nullable=False, server_default=""),
        sa.Column("edited_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_draft_revisions_draft_id", "draft_revisions", ["draft_id"])


def downgrade() -> None:
    op.drop_table("draft_revisions")
    op.drop_table("drafts")
    if op.get_bind().dialect.name == "postgresql":  # enum types outlive their tables on Postgres
        op.execute("DROP TYPE IF EXISTS draftformat")
        op.execute("DROP TYPE IF EXISTS draftstatus")
