import difflib

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_current_user, require_permission
from app.core.db import get_db
from app.models.draft import Draft, DraftRevision, DraftStatus
from app.core.permissions import Perm
from app.models.user import District, User
from app.schemas.drafts import (
    ApprovalDecision, DraftCreate, DraftDetail, DraftEdit, DraftOut, ReviewDecision,
)
from app.services import audit

router = APIRouter(prefix="/api/v1/drafts", tags=["drafts"])
S = DraftStatus


def _can_see(user: User, d: Draft) -> bool:
    """District-bound users only see their own district; state-level users (no district) see all."""
    return user.district_id is None or d.district_id == user.district_id


def _get(db: Session, user: User, draft_id: int) -> Draft:
    d = db.get(Draft, draft_id)
    if d is None or not _can_see(user, d):  # 404 (not 403) so out-of-district ids aren't revealed
        raise HTTPException(404, "Draft not found")
    return d


def _diff(old: str, new: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "previous", "current"))


def _require_status(d: Draft, *allowed: DraftStatus) -> None:
    if d.status not in allowed:
        raise HTTPException(409, f"Draft is '{d.status.value}'; action requires {[s.value for s in allowed]}")


def _need_comment(comment: str | None) -> str:
    if not comment or not comment.strip():
        raise HTTPException(422, "A comment is required when returning or rejecting a draft")
    return comment.strip()


def resolve_district(db: Session, user: User, district_id: int | None) -> int | None:
    """District-bound users are pinned to their own district; state-level users may pick any (or none)."""
    if user.district_id is not None:
        if district_id not in (None, user.district_id):
            raise HTTPException(403, "You can only act on your own district")
        return user.district_id
    if district_id is not None and db.get(District, district_id) is None:
        raise HTTPException(422, "Unknown district_id")
    return district_id


def make_draft(db: Session, user: User, ip: str | None, *, title: str, body: str, format, language: str,
               district_id: int | None, sources: list | None = None, audit_extra: dict | None = None) -> Draft:
    """Single place where drafts are created (manual and AI-generated). Commits."""
    district_id = resolve_district(db, user, district_id)
    d = Draft(title=title, body=body, format=format, language=language, district_id=district_id,
              created_by=user.id, sources=sources)
    d.revisions.append(DraftRevision(version=1, title=d.title, body=d.body, diff=_diff("", d.body), edited_by=user.id))
    db.add(d)
    db.flush()
    audit.record(db, "draft.create", user.id, "draft", d.id, ip,
                 {"format": d.format.value, "district_id": district_id, **(audit_extra or {})})
    db.commit()
    return d


@router.post("", response_model=DraftOut, status_code=201)
def create_draft(body: DraftCreate, request: Request, user: User = Depends(require_permission(Perm.DRAFT_WRITE)), db: Session = Depends(get_db)):
    return make_draft(db, user, client_ip(request), title=body.title, body=body.body, format=body.format,
                      language=body.language, district_id=body.district_id)


@router.get("", response_model=list[DraftOut])
def list_drafts(status: DraftStatus | None = None, limit: int = 50, offset: int = 0,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(Draft).order_by(Draft.id.desc()).limit(min(max(limit, 1), 200)).offset(max(offset, 0))
    if user.district_id is not None:
        q = q.where(Draft.district_id == user.district_id)
    if status:
        q = q.where(Draft.status == status)
    return db.scalars(q).all()


@router.get("/{draft_id}", response_model=DraftDetail)
def get_draft(draft_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _get(db, user, draft_id)


@router.patch("/{draft_id}", response_model=DraftOut)
def edit_draft(draft_id: int, body: DraftEdit, request: Request,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    d = _get(db, user, draft_id)
    is_author = d.status == S.DRAFT and user.id == d.created_by
    is_reviewer = (d.status == S.PENDING_REVIEW and user.can(Perm.DRAFT_REVIEW)
                   and user.id != d.created_by)
    if not (is_author or is_reviewer):
        raise HTTPException(403, "Not allowed to edit this draft in its current state")
    if body.expected_version != d.version:
        raise HTTPException(409, f"Draft changed (current version {d.version}); reload before editing")
    new_title, new_body = body.title or d.title, body.body if body.body is not None else d.body
    if (new_title, new_body) == (d.title, d.body):
        raise HTTPException(422, "No changes supplied")
    diff = _diff(d.body, new_body)
    d.title, d.body, d.version = new_title, new_body, d.version + 1
    d.revisions.append(DraftRevision(version=d.version, title=new_title, body=new_body, diff=diff, edited_by=user.id))
    audit.record(db, "draft.edit", user.id, "draft", d.id, client_ip(request),
                 {"version": d.version, "status": d.status.value, "diff": diff})
    db.commit()
    return d


@router.post("/{draft_id}/submit", response_model=DraftOut)
def submit(draft_id: int, request: Request, user: User = Depends(require_permission(Perm.DRAFT_WRITE)), db: Session = Depends(get_db)):
    """Author sends the draft for first-level review."""
    d = _get(db, user, draft_id)
    if user.id != d.created_by:
        raise HTTPException(403, "Only the author can submit a draft")
    _require_status(d, S.DRAFT)
    d.status = S.PENDING_REVIEW
    audit.record(db, "draft.submit", user.id, "draft", d.id, client_ip(request), {"version": d.version})
    db.commit()
    return d


@router.post("/{draft_id}/review", response_model=DraftOut)
def review(draft_id: int, body: ReviewDecision, request: Request,
           user: User = Depends(require_permission(Perm.DRAFT_REVIEW)), db: Session = Depends(get_db)):
    """Level 1: a reviewer forwards the draft for approval or returns it to the author."""
    d = _get(db, user, draft_id)
    _require_status(d, S.PENDING_REVIEW)
    if user.id == d.created_by:
        raise HTTPException(403, "You cannot review your own draft")
    if body.decision == "forward":
        d.status, d.reviewed_by, d.last_comment = S.PENDING_APPROVAL, user.id, body.comment
    else:
        d.status, d.last_comment = S.DRAFT, _need_comment(body.comment)
    audit.record(db, f"draft.review_{body.decision}", user.id, "draft", d.id, client_ip(request),
                 {"version": d.version, "comment": body.comment})
    db.commit()
    return d


@router.post("/{draft_id}/approve", response_model=DraftOut)
def approve(draft_id: int, body: ApprovalDecision, request: Request,
            user: User = Depends(require_permission(Perm.DRAFT_APPROVE)), db: Session = Depends(get_db)):
    """Level 2: an approver signs off, or rejects the draft back to the author."""
    d = _get(db, user, draft_id)
    _require_status(d, S.PENDING_APPROVAL)
    if user.id in (d.created_by, d.reviewed_by):
        raise HTTPException(403, "Separation of duties: approver must differ from author and reviewer")
    if body.decision == "approve":
        d.status, d.approved_by, d.last_comment = S.APPROVED, user.id, body.comment
    else:
        d.status, d.last_comment, d.reviewed_by = S.DRAFT, _need_comment(body.comment), None
    audit.record(db, f"draft.{body.decision}", user.id, "draft", d.id, client_ip(request),
                 {"version": d.version, "comment": body.comment})
    db.commit()
    return d


@router.post("/{draft_id}/publish", response_model=DraftOut)
def publish(draft_id: int, request: Request, user: User = Depends(require_permission(Perm.DRAFT_APPROVE)),
            db: Session = Depends(get_db)):
    """Marks an approved draft as published. NOTE: records status only; no external channel is integrated yet."""
    d = _get(db, user, draft_id)
    _require_status(d, S.APPROVED)
    d.status = S.PUBLISHED
    audit.record(db, "draft.publish", user.id, "draft", d.id, client_ip(request), {"version": d.version})
    db.commit()
    return d


@router.get("/{draft_id}/export", response_class=PlainTextResponse)
def export(draft_id: int, request: Request, user: User = Depends(require_permission(Perm.DRAFT_EXPORT)),
           db: Session = Depends(get_db)):
    """Plain-text export; only approved or published drafts can leave the system."""
    d = _get(db, user, draft_id)
    _require_status(d, S.APPROVED, S.PUBLISHED)
    audit.record(db, "draft.export", user.id, "draft", d.id, client_ip(request), {"version": d.version})
    db.commit()
    return f"{d.title}\n{'=' * len(d.title)}\n\n{d.body}\n"
