import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai import rag
from app.ai.embeddings import EmbedderUnavailable
from app.api.deps import client_ip, get_current_user, require_permission
from app.api.drafts import resolve_district
from app.core.db import get_db
from app.ingest.fetch import UnsafeURL, check_url, fetch
from app.ingest.pipeline import ingest_source
from app.models.intel import Post, Source, Topic
from app.core.permissions import Perm
from app.models.user import District, User
from app.nlp.alerts import compute_alerts, visible_filter
from app.nlp.topics import rebuild_topics
from app.services import appsettings, audit, usage

router = APIRouter(prefix="/api/v1/intel", tags=["intelligence"])
operator = require_permission(Perm.OPERATIONS)
system_admin = require_permission(Perm.SYSTEM_ADMIN)


def get_fetcher() -> Callable[[str], bytes]:  # a dependency so tests can supply canned feeds
    return fetch


class SourceIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    url: str = Field(min_length=8, max_length=1000)
    district_id: int | None = None


class SourcePatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    is_active: bool | None = None


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    url: str
    kind: str
    district_id: int | None
    is_active: bool
    last_fetched_at: datetime | None
    last_status: str | None
    last_error: str | None


class PostOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source_id: int
    title: str
    text: str
    url: str | None
    published_at: datetime | None
    fetched_at: datetime
    district_id: int | None
    language: str
    sentiment: str
    sentiment_score: float
    sentiment_model: str
    topic_id: int | None
    mentioned_district_id: int | None = None
    mention_term: str | None = None


class TopicOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    district_id: int | None
    label: str
    keywords: list[str]
    size: int
    created_at: datetime


def _src(db: Session, user: User, source_id: int) -> Source:
    s = db.get(Source, source_id)
    if s is None or (user.district_id is not None and s.district_id not in (None, user.district_id)):
        raise HTTPException(404, "Source not found")
    return s


@router.post("/sources", response_model=SourceOut, status_code=201)
def create_source(body: SourceIn, request: Request, user: User = Depends(system_admin), db: Session = Depends(get_db)):
    try:
        check_url(body.url)
    except UnsafeURL as e:
        raise HTTPException(422, f"Feed URL rejected: {e}")
    district_id = resolve_district(db, user, body.district_id)
    s = Source(name=body.name, url=body.url, district_id=district_id, created_by=user.id)
    db.add(s)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This feed URL is already configured")
    audit.record(db, "source.create", user.id, "source", s.id, client_ip(request), {"url": s.url, "district_id": district_id})
    db.commit()
    return s


@router.get("/sources", response_model=list[SourceOut])
def list_sources(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(visible_filter(select(Source).order_by(Source.id), user, Source)).all()


@router.patch("/sources/{source_id}", response_model=SourceOut)
def patch_source(source_id: int, body: SourcePatch, request: Request, user: User = Depends(system_admin), db: Session = Depends(get_db)):
    s = _src(db, user, source_id)
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(s, k, v)
    audit.record(db, "source.update", user.id, "source", s.id, client_ip(request), {"changes": changes})
    db.commit()
    return s


@router.post("/sources/{source_id}/ingest", dependencies=[Depends(appsettings.feature("ingestion"))])
def ingest_one(source_id: int, request: Request, user: User = Depends(operator), db: Session = Depends(get_db),
               fetcher: Callable[[str], bytes] = Depends(get_fetcher)):
    s = _src(db, user, source_id)
    t0 = time.perf_counter()
    res = ingest_source(db, s, fetcher)
    audit.record(db, "ingest.run", user.id, "source", s.id, client_ip(request),
                 {"fetched": res.fetched, "new": res.new, "error": res.error})
    db.commit()
    usage.record(db, "ingest", user.id, not res.error, int((time.perf_counter() - t0) * 1000), units=res.new)
    return res


@router.post("/ingest-all", dependencies=[Depends(appsettings.feature("ingestion"))])
def ingest_all(request: Request, user: User = Depends(operator), db: Session = Depends(get_db),
               fetcher: Callable[[str], bytes] = Depends(get_fetcher)):
    sources = db.scalars(visible_filter(select(Source).where(Source.is_active.is_(True)), user, Source)).all()
    t0 = time.perf_counter()
    results = [ingest_source(db, s, fetcher) for s in sources]
    audit.record(db, "ingest.run_all", user.id, None, None, client_ip(request),
                 {"sources": len(results), "new": sum(r.new for r in results), "errors": sum(1 for r in results if r.error)})
    db.commit()
    usage.record(db, "ingest", user.id, not any(r.error for r in results), int((time.perf_counter() - t0) * 1000),
                 units=sum(r.new for r in results))
    return results


@router.get("/posts", response_model=list[PostOut])
def list_posts(language: str | None = None, sentiment: str | None = None, topic_id: int | None = None,
               source_id: int | None = None, q: str | None = None, district_id: int | None = None,
               limit: int = 50, offset: int = 0,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    st = visible_filter(select(Post), user).order_by(func.coalesce(Post.published_at, Post.fetched_at).desc(), Post.id.desc())
    if district_id is not None:  # attributed district: the source's, else the one named in the text
        st = st.where(func.coalesce(Post.district_id, Post.mentioned_district_id) == district_id)
    for col, val in ((Post.language, language), (Post.sentiment, sentiment), (Post.topic_id, topic_id), (Post.source_id, source_id)):
        if val is not None:
            st = st.where(col == val)
    if q:
        like = f"%{q.replace('%', '').replace('_', '')[:100]}%"
        st = st.where(Post.title.ilike(like) | Post.text.ilike(like))
    return db.scalars(st.limit(min(max(limit, 1), 200)).offset(max(offset, 0))).all()


def _post(db: Session, user: User, post_id: int) -> Post:
    p = db.scalar(visible_filter(select(Post).where(Post.id == post_id), user))
    if p is None:
        raise HTTPException(404, "Post not found")
    return p


@router.get("/posts/{post_id}", response_model=PostOut)
def get_post(post_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _post(db, user, post_id)


@router.get("/posts/{post_id}/related-sources")
def related_sources(post_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Nearest official passages to this post. A retrieval aid for fact-checking: it does NOT decide whether the
    post is true or false."""
    p = _post(db, user, post_id)
    try:
        hits = rag.search(db, user, f"{p.title}. {p.text[:500]}", 3)
    except EmbedderUnavailable as e:
        raise HTTPException(503, str(e))
    floor = rag.min_score()
    return {"note": "Related official passages only; not a verdict on the claim.",
            "sources": [{"document_id": h.document.id, "title": h.document.title, "source_ref": h.document.source_ref,
                         "score": round(h.score, 4), "above_threshold": h.score >= floor, "text": h.chunk.text} for h in hits]}


@router.post("/topics/rebuild")
def rebuild(request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    if user.district_id is not None:
        raise HTTPException(403, "Topic rebuild covers all districts; it requires a state-level account")
    result = rebuild_topics(db)
    audit.record(db, "topics.rebuild", user.id, None, None, client_ip(request), result)
    db.commit()
    return result


@router.get("/topics", response_model=list[TopicOut])
def list_topics(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(visible_filter(select(Topic), user, Topic).order_by(Topic.size.desc())).all()


@router.get("/alerts")
def alerts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return compute_alerts(db, user)


@router.get("/summary")
def summary(days: int = 7, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    since = datetime.now(timezone.utc) - timedelta(days=min(max(days, 1), 90))
    base = visible_filter(select(Post), user).where(func.coalesce(Post.published_at, Post.fetched_at) >= since).subquery()

    def counts(col):
        return {k: n for k, n in db.execute(select(col, func.count()).select_from(base).group_by(col)).all()}

    names = {d.id: d.name for d in db.scalars(select(District)).all()}
    attr = func.coalesce(base.c.district_id, base.c.mentioned_district_id)  # source district, else district named in text
    by_district = [
        {"district_id": did, "district": names.get(did, "Not assigned"), "posts": n}
        for did, n in db.execute(select(attr, func.count()).select_from(base).group_by(attr)).all()]
    by_district.sort(key=lambda r: -r["posts"])
    neg = {did: n for did, n in db.execute(select(attr, func.count()).select_from(base)
                                           .where(base.c.sentiment == "negative").group_by(attr)).all()}
    for r in by_district:
        r["negative"] = neg.get(r["district_id"], 0)
    return {"days": days, "posts": db.scalar(select(func.count()).select_from(base)) or 0,
            "by_sentiment": counts(base.c.sentiment), "by_language": counts(base.c.language), "by_district": by_district}


@router.get("/trend")
def trend(days: int = 14, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Posts per IST calendar day by lexicon sentiment, zero-filled. Counts only; no smoothing or forecasting."""
    days = min(max(days, 1), 90)
    ist = timezone(timedelta(hours=5, minutes=30))
    today = datetime.now(ist).date()
    first = today - timedelta(days=days - 1)
    since = datetime.combine(first, datetime.min.time(), ist).astimezone(timezone.utc)
    base = visible_filter(select(Post), user).subquery()
    ts = func.coalesce(base.c.published_at, base.c.fetched_at)
    rows = db.execute(select(ts, base.c.sentiment).where(ts >= since).limit(100_000)).all()
    points = {first + timedelta(days=i): {"negative": 0, "neutral": 0, "positive": 0} for i in range(days)}
    for t, s in rows:
        t = t if isinstance(t, datetime) else datetime.fromisoformat(str(t))
        t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        d = t.astimezone(ist).date()
        if d in points and s in points[d]:
            points[d][s] += 1
    return {"days": days, "timezone": "IST", "points": [{"date": d.isoformat(), **v} for d, v in points.items()]}
