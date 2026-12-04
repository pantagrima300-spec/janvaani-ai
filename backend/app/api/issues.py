"""Issues (human-curated cross-source clusters), departments and the district overview.

Principles: the system suggests (department, priority) and explains; people decide (create, link, confirm, change status).
District-bound users only see issues for their own district or state-wide ones, and only posts they may already see.
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_current_user, require_permission
from app.api.drafts import resolve_district
from app.api.intel import PostOut
from app.core.db import get_db
from app.models.intel import Department, Issue, IssueEvent, IssuePost, Post, Topic
from app.core.permissions import Perm
from app.models.user import District, User
from app.nlp.alerts import visible_filter
from app.nlp.departments import suggest_department
from app.services import appsettings, audit
from app.services.issues import ACTIVE, STATUSES, check_transition
from app.services.priority import compute_priority

router = APIRouter(prefix="/api/v1", tags=["issues"])
issues_on = [Depends(appsettings.feature("issues"))]
operator = require_permission(Perm.OPERATIONS)
MAX_POSTS_PER_ISSUE = 500


class IssueIn(BaseModel):
    title: str = Field(min_length=5, max_length=300)
    topic_id: int | None = None
    post_ids: list[int] = Field(default_factory=list, max_length=MAX_POSTS_PER_ISSUE)
    district_id: int | None = None


class IssuePatch(BaseModel):
    title: str | None = Field(default=None, min_length=5, max_length=300)
    department_id: int | None = None
    clear_department: bool = False


class Transition(BaseModel):
    from_status: str  # what the caller believes the status is: rejects stale clicks
    to_status: str
    comment: str | None = Field(default=None, max_length=2000)


class LinkPosts(BaseModel):
    post_ids: list[int] = Field(min_length=1, max_length=MAX_POSTS_PER_ISSUE)


class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    is_active: bool


def _visible_issue(db: Session, user: User, issue_id: int) -> Issue:
    st = select(Issue).where(Issue.id == issue_id)
    if user.district_id is not None:
        st = st.where(Issue.district_id.is_(None) | (Issue.district_id == user.district_id))
    i = db.scalar(st)
    if i is None:
        raise HTTPException(404, "Issue not found")
    return i


def _posts(db: Session, issue_id: int) -> list[Post]:
    return list(db.scalars(select(Post).join(IssuePost, IssuePost.post_id == Post.id).where(IssuePost.issue_id == issue_id)
                           .order_by(func.coalesce(Post.published_at, Post.fetched_at).desc())).all())


def _brief(i: Issue, posts: list[Post], names: dict[int, str], depts: dict[int, str]) -> dict:
    pr = compute_priority(posts)
    return {
        "id": i.id, "title": i.title, "status": i.status, "district_id": i.district_id,
        "district": names.get(i.district_id) if i.district_id else "State-wide",
        "department_id": i.department_id, "department": depts.get(i.department_id),
        "suggested_department_id": i.suggested_department_id, "suggested_department": depts.get(i.suggested_department_id),
        "suggestion_basis": i.suggestion_basis, "origin_topic_label": i.origin_topic_label,
        "created_by": i.created_by, "created_at": i.created_at, "updated_at": i.updated_at,
        "post_count": len(posts), "priority": pr,
    }


def _lookups(db: Session) -> tuple[dict[int, str], dict[int, str]]:
    return ({d.id: d.name for d in db.scalars(select(District)).all()}, {d.id: d.name for d in db.scalars(select(Department)).all()})


def _suggest(db: Session, title: str, posts: list[Post]) -> tuple[int | None, list[str] | None]:
    s = suggest_department([title] + [f"{p.title}. {p.text[:300]}" for p in posts[:50]])
    if not s:
        return None, None
    dep = db.scalar(select(Department).where(Department.code == s[0], Department.is_active.is_(True)))
    return (dep.id, s[1]) if dep else (None, None)


@router.get("/departments", response_model=list[DepartmentOut])
def list_departments(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Department).where(Department.is_active.is_(True)).order_by(Department.name)).all()


@router.post("/issues", status_code=201, dependencies=issues_on)
def create_issue(body: IssueIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ids = list(dict.fromkeys(body.post_ids))
    origin = None
    if body.topic_id is not None:
        t = db.scalar(visible_filter(select(Topic).where(Topic.id == body.topic_id), user, Topic))
        if t is None:
            raise HTTPException(404, "Topic not found")
        origin = t.label
        ids += [i for i in db.scalars(visible_filter(select(Post.id).where(Post.topic_id == t.id), user)
                                      .limit(MAX_POSTS_PER_ISSUE)).all() if i not in ids]
    if not ids:
        raise HTTPException(422, "Give at least one post_id or a topic_id: an issue needs evidence")
    posts = list(db.scalars(visible_filter(select(Post).where(Post.id.in_(ids[:MAX_POSTS_PER_ISSUE])), user)).all())
    if len(posts) != len(set(ids[:MAX_POSTS_PER_ISSUE])):
        raise HTTPException(422, "Some posts do not exist or you cannot see them")

    if body.district_id is not None:
        district = body.district_id
    else:  # infer only when every post agrees; otherwise leave the issue state-wide
        ds = {p.district_id if p.district_id is not None else p.mentioned_district_id for p in posts}
        district = next(iter(ds)) if len(ds) == 1 else None
    district = resolve_district(db, user, district)
    dep_id, basis = _suggest(db, body.title, posts)
    issue = Issue(title=body.title, district_id=district, origin_topic_label=origin, suggested_department_id=dep_id,
                  suggestion_basis=basis, created_by=user.id)
    db.add(issue)
    db.flush()
    for p in posts:
        db.add(IssuePost(issue_id=issue.id, post_id=p.id, added_by=user.id))
    db.add(IssueEvent(issue_id=issue.id, from_status=None, to_status="open", comment="Created", user_id=user.id))
    audit.record(db, "issue.create", user.id, "issue", issue.id, client_ip(request),
                 {"posts": len(posts), "district_id": district, "from_topic": origin})
    db.commit()
    names, depts = _lookups(db)
    return _brief(issue, posts, names, depts)


@router.get("/issues", dependencies=issues_on)
def list_issues(status: str | None = None, district_id: int | None = None, department_id: int | None = None,
                limit: int = 100, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if status is not None and status not in STATUSES:
        raise HTTPException(422, "Unknown status")
    st = select(Issue)
    if user.district_id is not None:
        st = st.where(Issue.district_id.is_(None) | (Issue.district_id == user.district_id))
    for col, val in ((Issue.status, status), (Issue.district_id, district_id), (Issue.department_id, department_id)):
        if val is not None:
            st = st.where(col == val)
    issues = db.scalars(st.order_by(Issue.id.desc()).limit(min(max(limit, 1), 200))).all()
    names, depts = _lookups(db)
    out = [_brief(i, _posts(db, i.id), names, depts) for i in issues]
    # Active issues first, highest priority first; closed issues after.
    out.sort(key=lambda r: (r["status"] not in ACTIVE, -r["priority"]["score"]))
    return out


@router.get("/issues/{issue_id}", dependencies=issues_on)
def get_issue(issue_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    i = _visible_issue(db, user, issue_id)
    posts = _posts(db, i.id)
    visible_ids = set(db.scalars(visible_filter(select(Post.id).where(Post.id.in_([p.id for p in posts] or [0])), user)).all())
    names, depts = _lookups(db)
    out = _brief(i, posts, names, depts)
    out["posts"] = [PostOut.model_validate(p).model_dump(mode="json") for p in posts if p.id in visible_ids][:100]
    events = db.scalars(select(IssueEvent).where(IssueEvent.issue_id == i.id).order_by(IssueEvent.id)).all()
    out["events"] = [{"from_status": e.from_status, "to_status": e.to_status, "comment": e.comment, "user_id": e.user_id,
                      "ts": e.ts} for e in events]
    out["sources_count"] = len({p.source_id for p in posts})
    return out


@router.post("/issues/{issue_id}/transition", dependencies=issues_on)
def transition(issue_id: int, body: Transition, request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    i = _visible_issue(db, user, issue_id)
    if body.from_status != i.status:
        raise HTTPException(409, f"Issue is now '{i.status}', not '{body.from_status}'. Reload and try again.")
    err = check_transition(i.status, body.to_status, body.comment)
    if err:
        raise HTTPException(422, err)
    frm, i.status = i.status, body.to_status
    db.add(IssueEvent(issue_id=i.id, from_status=frm, to_status=i.status, comment=(body.comment or "").strip() or None, user_id=user.id))
    audit.record(db, "issue.transition", user.id, "issue", i.id, client_ip(request),
                 {"from": frm, "to": i.status, "comment": (body.comment or "")[:500]})
    db.commit()
    return get_issue(issue_id, user, db)


@router.patch("/issues/{issue_id}", dependencies=issues_on)
def update_issue(issue_id: int, body: IssuePatch, request: Request, user: User = Depends(operator), db: Session = Depends(get_db)):
    i = _visible_issue(db, user, issue_id)
    diff: dict = {}
    if body.title is not None and body.title != i.title:
        diff["title"] = {"from": i.title, "to": body.title}
        i.title = body.title
    if body.clear_department:
        if i.department_id is not None:
            diff["department_id"] = {"from": i.department_id, "to": None}
        i.department_id = None
    elif body.department_id is not None:
        dep = db.get(Department, body.department_id)
        if dep is None or not dep.is_active:
            raise HTTPException(422, "Unknown department")
        if dep.id != i.department_id:
            diff["department_id"] = {"from": i.department_id, "to": dep.id}
            i.department_id = dep.id
    if diff:
        audit.record(db, "issue.update", user.id, "issue", i.id, client_ip(request), {"diff": diff})
        db.commit()
    return get_issue(issue_id, user, db)


@router.post("/issues/{issue_id}/posts", dependencies=issues_on)
def link_posts(issue_id: int, body: LinkPosts, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    i = _visible_issue(db, user, issue_id)
    if i.status not in ACTIVE:
        raise HTTPException(409, "Reopen the issue before adding evidence")
    ids = list(dict.fromkeys(body.post_ids))
    found = set(db.scalars(visible_filter(select(Post.id).where(Post.id.in_(ids)), user)).all())
    if found != set(ids):
        raise HTTPException(422, "Some posts do not exist or you cannot see them")
    have = set(db.scalars(select(IssuePost.post_id).where(IssuePost.issue_id == i.id)).all())
    new = [p for p in ids if p not in have]
    if len(have) + len(new) > MAX_POSTS_PER_ISSUE:
        raise HTTPException(422, f"An issue can hold at most {MAX_POSTS_PER_ISSUE} posts")
    for pid in new:
        db.add(IssuePost(issue_id=i.id, post_id=pid, added_by=user.id))
    if new:
        i.updated_at = datetime.now(timezone.utc)
        audit.record(db, "issue.link_posts", user.id, "issue", i.id, client_ip(request), {"added": len(new)})
        db.commit()
    return get_issue(issue_id, user, db)


@router.get("/districts/overview", dependencies=[Depends(appsettings.feature("districts"))])
def districts_overview(days: int = 7, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Per-district counts. Posts are attributed to the source's district, else the district named in the text.
    District-bound users only get their own row (no cross-district tallies)."""
    days = min(max(days, 1), 90)
    since = datetime.now(timezone.utc) - timedelta(days=days)
    base = visible_filter(select(Post), user).where(func.coalesce(Post.published_at, Post.fetched_at) >= since).subquery()
    attr = func.coalesce(base.c.district_id, base.c.mentioned_district_id)
    posts = {d: n for d, n in db.execute(select(attr, func.count()).select_from(base).group_by(attr)).all()}
    neg = {d: n for d, n in db.execute(select(attr, func.count()).select_from(base).where(base.c.sentiment == "negative").group_by(attr)).all()}
    ds = select(District).order_by(District.name)
    if user.district_id is not None:
        ds = ds.where(District.id == user.district_id)
    districts = db.scalars(ds).all()

    ist = select(Issue).where(Issue.status.in_(ACTIVE))
    if user.district_id is not None:
        ist = ist.where(Issue.district_id == user.district_id)
    active = db.scalars(ist.where(Issue.district_id.is_not(None))).all()
    by_d: dict[int, list[Issue]] = {}
    for i in active:
        by_d.setdefault(i.district_id, []).append(i)
    rows = []
    for d in districts:
        scored = [(compute_priority(_posts(db, i.id))["score"], i) for i in by_d.get(d.id, [])]
        top = max(scored, key=lambda x: x[0], default=None)
        n = posts.get(d.id, 0)
        rows.append({"district_id": d.id, "code": d.code, "name": d.name, "posts": n, "negative": neg.get(d.id, 0),
                     "negative_share": round(neg.get(d.id, 0) / n, 3) if n else None, "active_issues": len(scored),
                     "top_issue": {"id": top[1].id, "title": top[1].title, "score": top[0]} if top else None})
    return {"days": days, "districts": rows,
            "unassigned_posts": 0 if user.district_id is not None else posts.get(None, 0),
            "note": "District comes from the source's configured district, else from a district named in the text "
                    "(rule-based, unvalidated). Posts naming no district or several are unassigned."}
