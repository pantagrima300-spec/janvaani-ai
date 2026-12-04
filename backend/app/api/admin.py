"""Runtime settings and usage monitoring, plus a read-only feature map for the UI."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_current_user, require_permission
from app.core.config import get_settings
from app.core.db import get_db
from app.models.appsetting import UsageEvent
from app.core.permissions import Perm
from app.models.user import User
from app.services import appsettings, audit

router = APIRouter(prefix="/api/v1", tags=["admin"])
system_admin = require_permission(Perm.SYSTEM_ADMIN)
IST = timezone(timedelta(hours=5, minutes=30))
MAX_EVENTS = 200_000


class FeaturesIn(BaseModel):
    features: dict[str, bool] = Field(min_length=1)


class AiIn(BaseModel):
    llm_provider: str | None = None
    ollama_llm_model: str | None = None
    gemini_model: str | None = None
    confirm_external: bool = False


def _view(db: Session) -> dict:
    s = get_settings()
    emb = None
    try:
        from app.ai.embeddings import get_embedder
        emb = get_embedder().name
    except Exception:  # noqa: BLE001 - the settings page must load even if the embedder is down
        emb = None
    return {
        "features": [{"key": k, "label": v, "enabled": on} for (k, v), on in zip(appsettings.FEATURES.items(), appsettings.get_features(db).values())],
        "ai": appsettings.effective_ai(db),
        "read_only": {
            "embedder": emb, "embedding_backend_env": s.embedding_backend, "environment": s.environment,
            "note": "The embedding model, API keys, database URL and security settings are set in the server environment, not here.",
        },
    }


@router.get("/features")
def features(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Which modules are switched on. Used by the UI to hide menu items; the server enforces this independently."""
    return appsettings.get_features(db)


@router.get("/admin/settings")
def get_admin_settings(_: User = Depends(system_admin), db: Session = Depends(get_db)):
    return _view(db)


@router.put("/admin/settings/features")
def put_features(body: FeaturesIn, request: Request, user: User = Depends(system_admin), db: Session = Depends(get_db)):
    diff = appsettings.set_features(db, body.features, user.id)
    if diff:
        audit.record(db, "settings.features_update", user.id, "settings", "features", client_ip(request), {"diff": diff})
    db.commit()
    return _view(db)


@router.put("/admin/settings/ai")
def put_ai(body: AiIn, request: Request, user: User = Depends(system_admin), db: Session = Depends(get_db)):
    diff = appsettings.set_ai(db, body.model_dump(exclude={"confirm_external"}) | {"confirm_external": body.confirm_external},
                              user.id)
    if diff:  # no secret is ever part of this record
        audit.record(db, "settings.ai_update", user.id, "settings", "ai", client_ip(request),
                     {"diff": diff, "external_confirmed": body.confirm_external})
    db.commit()
    return _view(db)


def _pct(vals: list[int], q: float) -> int:
    if not vals:
        return 0
    v = sorted(vals)
    return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]


@router.get("/admin/usage")
def usage_report(days: int = 14, user: User = Depends(system_admin), db: Session = Depends(get_db)):
    """Counts, error rates and latency per operation over the last `days` days (IST calendar days).

    These are raw operation counts. There is no cost estimate: the platform has no pricing data and no billing."""
    days = min(max(days, 1), 90)
    today = datetime.now(IST).date()
    first = today - timedelta(days=days - 1)
    since = datetime.combine(first, datetime.min.time(), IST).astimezone(timezone.utc)
    rows = db.scalars(select(UsageEvent).where(UsageEvent.ts >= since).order_by(UsageEvent.id.desc()).limit(MAX_EVENTS)).all()

    kinds = sorted({r.kind for r in rows} | {"generate", "search", "ingest", "login"})
    totals = {}
    for k in kinds:
        ev = [r for r in rows if r.kind == k]
        lat = [r.latency_ms for r in ev if r.kind != "login"]
        totals[k] = {"count": len(ev), "errors": sum(not r.ok for r in ev),
                     "avg_ms": round(sum(lat) / len(lat)) if lat else None, "p95_ms": _pct(lat, 0.95) if lat else None,
                     "units": sum(r.units or 0 for r in ev)}
    daily = {first + timedelta(days=i): {k: 0 for k in kinds} for i in range(days)}
    for r in rows:
        t = r.ts if r.ts.tzinfo else r.ts.replace(tzinfo=timezone.utc)
        d = t.astimezone(IST).date()
        if d in daily:
            daily[d][r.kind] += 1
    per_user: dict[int, int] = {}
    for r in rows:
        if r.user_id is not None and r.kind != "login":
            per_user[r.user_id] = per_user.get(r.user_id, 0) + 1
    emails = {u.id: u.email for u in db.scalars(select(User).where(User.id.in_(list(per_user) or [0]))).all()}
    top = sorted(per_user.items(), key=lambda kv: -kv[1])[:10]
    return {"days": days, "timezone": "IST", "truncated": len(rows) >= MAX_EVENTS, "totals": totals,
            "daily": [{"date": d.isoformat(), **v} for d, v in daily.items()],
            "top_users": [{"user_id": uid, "email": emails.get(uid), "operations": n} for uid, n in top],
            "note": "Counts and timings only. No prompts or document text are stored, and no cost is estimated."}
