from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.user import utcnow


class AppSetting(Base):
    """Runtime settings as JSON by key ('features', 'ai'). Never holds secrets."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class UsageEvent(Base):
    """One row per metered operation. Counts and timings only: no prompts, no document text, no cost figures."""

    __tablename__ = "usage_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)  # generate | search | ingest | login
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean)
    latency_ms: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)  # e.g. ollama:llama3
    units: Mapped[int | None] = mapped_column(Integer, nullable=True)  # generate: output characters; ingest: new posts
