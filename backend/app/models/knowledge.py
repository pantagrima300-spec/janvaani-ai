from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.user import utcnow


class Document(Base):
    """An official source document (gazette, policy, verified announcement)."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    source_ref: Mapped[str | None] = mapped_column(String(300), nullable=True)  # gazette no., URL, etc.
    language: Mapped[str] = mapped_column(String(8), default="en")
    # NULL = state-wide (readable by everyone for grounding); otherwise district-specific.
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), nullable=True, index=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)  # rejects duplicate uploads
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    chunks: Mapped[list["Chunk"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[bytes] = mapped_column(LargeBinary)  # float32, L2-normalised
    embedding_model: Mapped[str] = mapped_column(String(100), index=True)  # only same-model vectors are compared

    document: Mapped[Document] = relationship(back_populates="chunks")
