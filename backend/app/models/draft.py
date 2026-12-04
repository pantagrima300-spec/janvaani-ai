import enum
from datetime import datetime

from sqlalchemy import JSON, DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.user import utcnow


class DraftStatus(str, enum.Enum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    PUBLISHED = "published"


class DraftFormat(str, enum.Enum):
    PRESS_NOTE = "press_note"
    WHATSAPP_BULLETIN = "whatsapp_bulletin"
    SOCIAL_THREAD = "social_thread"


def _vals(e):
    return [m.value for m in e]


class Draft(Base):
    __tablename__ = "drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    format: Mapped[DraftFormat] = mapped_column(Enum(DraftFormat, values_callable=_vals, name="draftformat"))
    language: Mapped[str] = mapped_column(String(8), default="en")  # en | hi | ...
    status: Mapped[DraftStatus] = mapped_column(
        Enum(DraftStatus, values_callable=_vals, name="draftstatus"), default=DraftStatus.DRAFT, index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)  # optimistic-concurrency counter
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), nullable=True, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    last_comment: Mapped[str | None] = mapped_column(Text, nullable=True)  # latest return/reject reason
    sources: Mapped[list | None] = mapped_column(JSON, nullable=True)  # reserved for RAG citations
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    revisions: Mapped[list["DraftRevision"]] = relationship(
        back_populates="draft", order_by="DraftRevision.version", cascade="all, delete-orphan"
    )


class DraftRevision(Base):
    """Every saved version of a draft, with a unified diff from the previous one."""

    __tablename__ = "draft_revisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    draft_id: Mapped[int] = mapped_column(ForeignKey("drafts.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    diff: Mapped[str] = mapped_column(Text, default="")
    edited_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    draft: Mapped[Draft] = relationship(back_populates="revisions")
