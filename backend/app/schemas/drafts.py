from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.draft import DraftFormat, DraftStatus


class DraftCreate(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    body: str = Field(min_length=1, max_length=20000)
    format: DraftFormat
    language: str = Field(default="en", pattern=r"^[a-z]{2,3}$")
    district_id: int | None = None


class DraftEdit(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=300)
    body: str | None = Field(default=None, min_length=1, max_length=20000)
    expected_version: int  # reject the edit if someone else saved in between


class ReviewDecision(BaseModel):
    decision: Literal["forward", "return"]
    comment: str | None = Field(default=None, max_length=2000)


class ApprovalDecision(BaseModel):
    decision: Literal["approve", "reject"]
    comment: str | None = Field(default=None, max_length=2000)


class RevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    version: int
    title: str
    body: str
    diff: str
    edited_by: int
    created_at: datetime


class DraftOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    body: str
    format: DraftFormat
    language: str
    status: DraftStatus
    version: int
    district_id: int | None
    created_by: int
    reviewed_by: int | None
    approved_by: int | None
    last_comment: str | None
    sources: list | None
    created_at: datetime
    updated_at: datetime


class DraftDetail(DraftOut):
    revisions: list[RevisionOut]
