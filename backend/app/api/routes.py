import logging
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_current_user, require_permission
from app.core.db import get_db
from app.core.permissions import Perm
from app.models.audit import AuditLog
from app.models.user import District, User
from app.schemas import AnchorOut, AuditOut, ChainStatus, DistrictCreate, DistrictOut
from app.services import audit
from app.services.report import IST, build_audit_pdf

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")
system_admin = require_permission(Perm.SYSTEM_ADMIN)
audit_viewer = require_permission(Perm.AUDIT_VIEW)


@router.get("/districts", response_model=list[DistrictOut], tags=["districts"])
def list_districts(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(select(District).order_by(District.name)).all()


@router.post("/districts", response_model=DistrictOut, status_code=201, tags=["districts"])
def create_district(body: DistrictCreate, request: Request, actor: User = Depends(system_admin), db: Session = Depends(get_db)):
    d = District(code=body.code.upper(), name=body.name)
    db.add(d)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "District code or name already exists")
    audit.record(db, "district.create", actor.id, "district", d.id, client_ip(request), {"code": d.code})
    db.commit()
    return d


@router.get("/audit", response_model=list[AuditOut], tags=["audit"])
def list_audit(action: str | None = None, user_id: int | None = None, limit: int = 50, offset: int = 0,
               _: User = Depends(audit_viewer), db: Session = Depends(get_db)):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(min(max(limit, 1), 200)).offset(max(offset, 0))
    if action:
        q = q.where(AuditLog.action == action)
    if user_id is not None:
        q = q.where(AuditLog.user_id == user_id)
    return db.scalars(q).all()


@router.get("/audit/verify", response_model=ChainStatus, tags=["audit"])
def verify_audit(anchor: str | None = None, _: User = Depends(audit_viewer), db: Session = Depends(get_db)):
    """Verify every hash and MAC. With `anchor=<id>:<hash>` (recorded earlier outside the database) it also detects removal
    of the newest entries, which a hash chain alone cannot."""
    parsed = None
    if anchor:
        try:
            parsed = audit.parse_anchor(anchor)
        except ValueError as e:
            raise HTTPException(422, str(e))
    return ChainStatus(**audit.verify_detail(db, parsed).__dict__)


@router.get("/audit/anchor", response_model=AnchorOut, tags=["audit"])
def audit_anchor(_: User = Depends(audit_viewer), db: Session = Depends(get_db)):
    a = audit.current_anchor(db)
    return AnchorOut(anchor=f"{a[0]}:{a[1]}" if a else None, entries=a[2] if a else 0, generated_at=datetime.now(timezone.utc),
                     note="Record this value somewhere the database administrator cannot edit (a signed register, print, or "
                          "another system). Later, pass it to /audit/verify?anchor= to prove no newer entries were removed.")


MAX_REPORT_ROWS = 5000


@router.get("/audit/report.pdf", tags=["audit"], response_class=Response)
def audit_report(request: Request, date_from: date | None = None, date_to: date | None = None,
                 action: str | None = None, user_id: int | None = None, limit: int = 2000,
                 actor: User = Depends(audit_viewer), db: Session = Depends(get_db)):
    """Compliance PDF of the audit trail. Dates are IST calendar days (inclusive). The export is itself audited."""
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "date_from must not be after date_to")
    limit = min(max(limit, 1), MAX_REPORT_ROWS)
    cond = []
    if date_from:  # IST day boundaries -> UTC (the database stores UTC)
        cond.append(AuditLog.ts >= datetime.combine(date_from, time.min, IST).astimezone(timezone.utc))
    if date_to:
        cond.append(AuditLog.ts < datetime.combine(date_to + timedelta(days=1), time.min, IST).astimezone(timezone.utc))
    if action:
        cond.append(AuditLog.action == action)
    if user_id is not None:
        cond.append(AuditLog.user_id == user_id)

    chain = audit.verify_detail(db)
    ok, bad = chain.ok, chain.first_bad_id
    total = db.scalar(select(func.count(AuditLog.id))) or 0
    matched = db.scalar(select(func.count(AuditLog.id)).where(*cond)) or 0
    entries = db.scalars(select(AuditLog).where(*cond).order_by(AuditLog.id).limit(limit)).all()
    head = db.scalar(select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1))
    users = {u.id: u.email for u in db.scalars(select(User)).all()}
    now = datetime.now(timezone.utc)
    pdf = build_audit_pdf(entries, users, {
        "generated_at": now, "generated_by": f"{actor.full_name} <{actor.email}> ({actor.role.value})",
        "filters": {"date_from": date_from, "date_to": date_to, "action": action, "user_id": user_id},
        "matched": matched, "truncated": matched > len(entries), "total": total,
        "chain_ok": ok, "chain_bad_id": bad, "head_hash": head, "head_id": chain.head_id,
        "keyed_entries": chain.keyed_entries, "legacy_entries": chain.legacy_entries, "chain_reason": chain.reason,
    })
    audit.record(db, "audit.export", actor.id, "audit_report", None, client_ip(request),
                 {"entries": len(entries), "chain_ok": ok, "date_from": str(date_from) if date_from else None, "date_to": str(date_to) if date_to else None,
                  "action": action, "user_id": user_id})
    db.commit()
    name = f"audit-report-{now.astimezone(IST):%Y%m%d-%H%M}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                                "Cache-Control": "no-store"})
