import itertools
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import cli
from app.core.db import SessionLocal
from app.ingest.pipeline import ingest_source
from app.models.intel import Post, Source
from app.models.user import District, Role, User
from app.nlp.departments import suggest_department
from app.nlp.geo import detect_district
from app.services.issues import check_transition
from app.services.priority import WEIGHTS, compute_priority
from tests.conftest import PW, make_user
from tests.test_intel import rss

A, S, D = Role.ANALYST, Role.DEPARTMENT_ADMIN, Role.SUPER_ADMIN
API = "/api/v1"
_n = itertools.count()


# ---------- location gazetteer ----------
@pytest.mark.parametrize("text,code", [
    ("Water crisis in Haldwani as pipelines burst", "NTL"),
    ("Dehradun traffic jam near ISBT", "DDN"),
    ("देहरादून में बारिश से जलभराव", "DDN"),
    ("पिथौरागढ़ में भूस्खलन", "PTH"),
    ("पिथौरागढ़ में भूस्खलन".replace("ढ़", "ढ़"), "PTH"),  # decomposed nukta spelling matches too
    ("Kedarnath yatra suspended after rain", "RDP"),
    ("Udham Singh Nagar farmers protest", "USN"),
])
def test_detect_district_hits(text, code):
    assert detect_district(text)[0] == code


@pytest.mark.parametrize("text", [
    "Nothing about any place here",
    "Srinagar weather update",                       # ambiguous (also J&K): deliberately not in the list
    "Pilgrims travel from Haridwar to Kedarnath",    # two districts named: refuse to guess
    "Almoraxyz is not a place",                      # whole-word matching for Latin names
])
def test_detect_district_refuses_to_guess(text):
    assert detect_district(text) is None


def test_detect_district_returns_matched_term():
    assert detect_district("Landslide near Joshimath")[1] == "joshimath"


# ---------- department suggestion ----------
def test_department_needs_two_keywords_and_a_clear_lead():
    code, kws = suggest_department(["Drinking water supply disrupted; pipeline burst, tanker sent"])
    assert code == "WATER" and {"drinking water", "pipeline"} <= set(kws)
    assert suggest_department(["a single mention of electricity only"]) is None       # one hit is not enough
    assert suggest_department(["hospital doctor", "bijli electricity transformer"]) is None  # tie: no guess
    assert suggest_department(["nothing relevant"]) is None


# ---------- lifecycle ----------
def test_transition_rules():
    assert check_transition("open", "monitoring", None) is None
    assert check_transition("open", "escalated", None) == "A comment is required for this change"
    assert check_transition("open", "resolved", "fixed by PWD") is None
    assert check_transition("escalated", "dismissed", "x") is not None            # not an allowed move
    assert check_transition("resolved", "open", "") is not None                    # reopen needs a reason
    assert check_transition("resolved", "open", "recurred") is None
    assert check_transition("open", "banana", "x") == "Unknown status 'banana'"


# ---------- priority ----------
def _post(h_ago, sent="neutral", src=1, did=None, now=None):
    now = now or datetime(2031, 6, 1, tzinfo=timezone.utc)
    return Post(source_id=src, uid="u", title="t", text="x", published_at=now - timedelta(hours=h_ago), fetched_at=now,
                district_id=did, mentioned_district_id=None, language="en", sentiment=sent, sentiment_score=0, sentiment_model="t")


def test_priority_is_explained_and_sums():
    now = datetime(2031, 6, 1, tzinfo=timezone.utc)
    posts = [_post(h, "negative", src=h % 3, did=h % 2 + 1, now=now) for h in range(1, 13)] + [_post(100, now=now)]
    r = compute_priority(posts, now)
    assert {c["key"] for c in r["components"]} == set(WEIGHTS)
    assert abs(sum(c["contribution"] for c in r["components"]) - r["score"]) <= 1  # rounding only
    assert r["score"] > 35 and r["band"] in ("medium", "high") and "uncalibrated" in r["caveat"]
    vol = next(c for c in r["components"] if c["key"] == "volume")
    assert vol["raw"] == 12 and "12 posts" in vol["detail"]


def test_priority_empty_and_old_posts_score_zero():
    now = datetime(2031, 6, 1, tzinfo=timezone.utc)
    assert compute_priority([], now)["score"] == 0
    assert compute_priority([_post(24 * 30, "negative", now=now)], now)["score"] <= 15  # only "spread" can contribute


def test_priority_rises_with_volume_and_corroboration():
    now = datetime(2031, 6, 1, tzinfo=timezone.utc)
    few = compute_priority([_post(1, "negative", src=1, now=now)] * 2, now)["score"]
    many = compute_priority([_post(h, "negative", src=h % 4, now=now) for h in range(1, 21)], now)["score"]
    assert many > few


# ---------- API ----------
def _seed(did=None, mentioned=None, n=6, sent="negative", title="Drinking water supply disrupted, pipeline burst", hours=2):
    k = next(_n)
    with SessionLocal() as db:
        u = db.scalars(select(User)).first()
        src = Source(name=f"iss-{k}", url=f"http://93.184.216.34/iss-{k}", district_id=did, created_by=u.id)
        db.add(src)
        db.flush()
        now = datetime.now(timezone.utc)
        ids = []
        for i in range(n):
            p = Post(source_id=src.id, uid=f"i{k}-{i}", title=f"{title} {i}", text="tanker sent", published_at=now - timedelta(hours=hours + i),
                     district_id=did, mentioned_district_id=mentioned, language="en", sentiment=sent, sentiment_score=-0.5, sentiment_model="t")
            db.add(p)
            db.flush()
            ids.append(p.id)
        db.commit()
        return ids


def _user(client, role, did=None):
    email = f"iss{next(_n)}@test.in"
    make_user(email, role, district_id=did)
    r = client.post(f"{API}/auth/login", data={"username": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _did(code):
    with SessionLocal() as db:
        return db.scalar(select(District.id).where(District.code == code))


def test_create_issue_infers_district_and_suggests_department(client, tokens):
    ids = _seed(did=_did("NTL"))
    r = client.post(f"{API}/issues", headers=tokens[A], json={"title": "Water shortage in Haldwani", "post_ids": ids})
    assert r.status_code == 201, r.text
    i = r.json()
    assert i["status"] == "open" and i["district_id"] == _did("NTL") and i["post_count"] == 6
    assert i["suggested_department"].startswith("Drinking Water") and i["department"] is None  # suggested, NOT confirmed
    assert "pipeline" in i["suggestion_basis"]
    assert i["priority"]["score"] > 0 and len(i["priority"]["components"]) == 5
    assert client.get(f"{API}/audit?action=issue.create&limit=1", headers=tokens[D]).json()[0]["entity_id"] == str(i["id"])


def test_issue_needs_evidence_and_visible_posts(client, tokens):
    assert client.post(f"{API}/issues", headers=tokens[A], json={"title": "No evidence here"}).status_code == 422
    assert client.post(f"{API}/issues", headers=tokens[A], json={"title": "Ghost posts", "post_ids": [999999]}).status_code == 422
    ddn_user = _user(client, A, _did("DDN"))
    other = _seed(did=_did("PTH"))  # a Pithoragarh post is invisible to a Dehradun user
    assert client.post(f"{API}/issues", headers=ddn_user, json={"title": "Not my district", "post_ids": other}).status_code == 422


def test_mixed_district_posts_make_a_statewide_issue(client, tokens):
    ids = _seed(did=_did("ALM"), n=2) + _seed(did=_did("CHM"), n=2)
    i = client.post(f"{API}/issues", headers=tokens[A], json={"title": "Road closures across hills", "post_ids": ids}).json()
    assert i["district_id"] is None and i["district"] == "State-wide"
    assert next(c for c in i["priority"]["components"] if c["key"] == "spread")["raw"] == 2


def test_lifecycle_permissions_comments_and_history(client, tokens):
    iid = client.post(f"{API}/issues", headers=tokens[A], json={"title": "Lifecycle test issue", "post_ids": _seed()}).json()["id"]
    T = f"{API}/issues/{iid}/transition"
    mv = lambda h, frm, to, c=None: client.post(T, headers=h, json={"from_status": frm, "to_status": to, "comment": c})
    assert mv(tokens[A], "open", "monitoring").status_code == 403                      # analysts cannot change status
    assert mv(tokens[S], "open", "escalated").status_code == 422                       # comment required
    assert mv(tokens[S], "monitoring", "resolved", "x").status_code == 409             # stale from_status
    assert mv(tokens[S], "open", "monitoring").status_code == 200
    assert mv(tokens[S], "monitoring", "escalated", "Director attention please").json()["status"] == "escalated"
    assert mv(tokens[S], "escalated", "open", "x").status_code == 422                  # not allowed from escalated
    assert mv(tokens[D], "escalated", "resolved", "PWD cleared the road").json()["status"] == "resolved"
    assert client.post(f"{API}/issues/{iid}/posts", headers=tokens[A], json={"post_ids": _seed()}).status_code == 409  # closed
    assert mv(tokens[S], "resolved", "open", "").status_code == 422                    # reopen needs a reason
    d = mv(tokens[S], "resolved", "open", "Water cut again").json()
    assert [e["to_status"] for e in d["events"]] == ["open", "monitoring", "escalated", "resolved", "open"]
    assert d["events"][3]["comment"] == "PWD cleared the road"
    assert client.get(f"{API}/audit?action=issue.transition&limit=1", headers=tokens[D]).json()[0]["details"]["to"] == "open"


def test_department_confirmation_and_link_posts(client, tokens):
    iid = client.post(f"{API}/issues", headers=tokens[A], json={"title": "Department confirm test", "post_ids": _seed(n=3)}).json()["id"]
    deps = client.get(f"{API}/departments", headers=tokens[A]).json()
    assert len(deps) >= 9 and any(d["code"] == "WATER" for d in deps)
    roads = next(d["id"] for d in deps if d["code"] == "ROADS")
    assert client.patch(f"{API}/issues/{iid}", headers=tokens[A], json={"department_id": roads}).status_code == 403
    r = client.patch(f"{API}/issues/{iid}", headers=tokens[S], json={"department_id": roads}).json()
    assert r["department_id"] == roads and r["department"].startswith("Roads")
    assert client.patch(f"{API}/issues/{iid}", headers=tokens[S], json={"department_id": 9999}).status_code == 422
    assert client.patch(f"{API}/issues/{iid}", headers=tokens[S], json={"clear_department": True}).json()["department_id"] is None
    more = _seed(n=2)
    d = client.post(f"{API}/issues/{iid}/posts", headers=tokens[A], json={"post_ids": more + more}).json()
    assert d["post_count"] == 5  # duplicates ignored
    assert client.post(f"{API}/issues/{iid}/posts", headers=tokens[A], json={"post_ids": more}).json()["post_count"] == 5  # idempotent


def test_issue_visibility_is_district_scoped(client, tokens):
    pth = client.post(f"{API}/issues", headers=tokens[A], json={"title": "Pithoragarh only issue", "post_ids": _seed(did=_did("PTH"))}).json()
    ddn = _user(client, A, _did("DDN"))
    assert client.get(f"{API}/issues/{pth['id']}", headers=ddn).status_code == 404
    assert pth["id"] not in [i["id"] for i in client.get(f"{API}/issues", headers=ddn).json()]
    assert pth["id"] in [i["id"] for i in client.get(f"{API}/issues?district_id={_did('PTH')}", headers=tokens[A]).json()]
    assert client.post(f"{API}/issues/{pth['id']}/transition", headers=_user(client, S, _did("DDN")),
                       json={"from_status": "open", "to_status": "monitoring"}).status_code == 404


def test_issue_list_orders_active_by_priority_then_closed(client, tokens):
    rows = client.get(f"{API}/issues", headers=tokens[A]).json()
    active = [r for r in rows if r["status"] in ("open", "monitoring", "escalated")]
    assert [r["priority"]["score"] for r in active] == sorted((r["priority"]["score"] for r in active), reverse=True)
    first_closed = next((k for k, r in enumerate(rows) if r["status"] not in ("open", "monitoring", "escalated")), len(rows))
    assert all(r["status"] in ("open", "monitoring", "escalated") for r in rows[:first_closed])
    assert client.get(f"{API}/issues?status=bogus", headers=tokens[A]).status_code == 422


def test_ingest_records_mentioned_district_and_term(client):
    with SessionLocal() as db:
        u = db.scalars(select(User)).first()
        src = Source(name="geo-feed", url="http://93.184.216.34/geo", district_id=None, created_by=u.id)
        db.add(src)
        db.commit()
        feed = rss([("Landslide blocks road near Joshimath", "Traffic halted"), ("Statewide budget announced", "No place named"),
                    ("Pilgrims go from Haridwar to Kedarnath", "two districts")])
        res = ingest_source(db, src, lambda url: feed)
        assert res.new == 3
        posts = {p.title: p for p in db.scalars(select(Post).where(Post.source_id == src.id)).all()}
        j = posts["Landslide blocks road near Joshimath"]
        assert j.mentioned_district_id == _did("CHM") and j.mention_term == "joshimath" and j.district_id is None
        assert posts["Statewide budget announced"].mentioned_district_id is None
        assert posts["Pilgrims go from Haridwar to Kedarnath"].mentioned_district_id is None


def test_reclassify_cli_fills_missing_mentions(client):
    k = next(_n)
    with SessionLocal() as db:
        u = db.scalars(select(User)).first()
        src = Source(name=f"old-{k}", url=f"http://93.184.216.34/old-{k}", created_by=u.id)
        db.add(src)
        db.flush()
        p = Post(source_id=src.id, uid=f"old{k}", title="Flood alert in Rudrapur", text="x", fetched_at=datetime.now(timezone.utc),
                 language="en", sentiment="neutral", sentiment_score=0, sentiment_model="t")
        db.add(p)
        db.commit()
        pid = p.id
    assert cli.reclassify_locations(None) == 0
    with SessionLocal() as db:
        assert db.get(Post, pid).mentioned_district_id == _did("USN")


def test_districts_overview_and_scoping(client, tokens):
    _seed(did=None, mentioned=_did("UTK"), n=3)
    o = client.get(f"{API}/districts/overview", headers=tokens[A]).json()
    assert len(o["districts"]) == 13 and "unvalidated" in o["note"]
    utk = next(r for r in o["districts"] if r["code"] == "UTK")
    assert utk["posts"] >= 3 and utk["negative_share"] is not None
    ddn = client.get(f"{API}/districts/overview", headers=_user(client, A, _did("DDN"))).json()
    assert [r["code"] for r in ddn["districts"]] == ["DDN"] and ddn["unassigned_posts"] == 0
