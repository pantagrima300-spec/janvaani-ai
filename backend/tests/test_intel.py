from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

import httpx
import pytest

from app.api.intel import get_fetcher
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.ingest import fetch as fetch_mod
from app.ingest.feeds import FeedError, parse_feed
from app.ingest.fetch import FetchError, UnsafeURL, check_url
from app.main import app
from app.models.intel import Post, Source
from app.models.user import Role, User
from app.nlp.alerts import compute_alerts
from app.nlp.language import detect_language
from app.nlp.sentiment import score_text
from app.nlp.topics import label_clusters
from tests.conftest import PW, make_user

A, S, D = Role.ANALYST, Role.DEPARTMENT_ADMIN, Role.SUPER_ADMIN
I = "/api/v1/intel"


# ---------- helpers ----------
def rss(items: list[tuple[str, str]], pub: str = "Wed, 02 Dec 2026 10:00:00 +0000") -> bytes:
    body = "".join(f"<item><title>{escape(t)}</title><link>http://news.example/{abs(hash(t))}</link>"
                   f"<description>{escape(d)}</description><pubDate>{pub}</pubDate></item>" for t, d in items)
    return f"<?xml version='1.0'?><rss version='2.0'><channel><title>x</title>{body}</channel></rss>".encode()


FEEDS: dict[str, bytes | Exception] = {}


def fake_fetcher(url: str) -> bytes:
    v = FEEDS.get(url, FetchError("no canned feed for this URL"))
    if isinstance(v, Exception):
        raise v
    return v


@pytest.fixture(scope="module", autouse=True)
def _override():
    app.dependency_overrides[get_fetcher] = lambda: fake_fetcher
    yield
    app.dependency_overrides.pop(get_fetcher, None)


def _login(client, email, role, district_id=None):
    make_user(email, role, district_id=district_id)
    r = client.post("/api/v1/auth/login", data={"username": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def dist(client):
    return {"ddn_officer": _login(client, "intel_ddn_off@test.in", S, 5), "ddn_analyst": _login(client, "intel_ddn_an@test.in", A, 5),
            "hrd_analyst": _login(client, "intel_hrd_an@test.in", A, 6)}


def _mk_source(client, h, url, name="Feed", district_id=None):
    r = client.post(f"{I}/sources", headers=h, json={"name": name, "url": url, "district_id": district_id})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ---------- SSRF guard ----------
@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://93.184.216.34/x", "http://127.0.0.1/feed", "http://localhost/feed",
    "http://169.254.169.254/latest/meta-data", "http://10.0.0.5/f", "http://192.168.1.1/f", "http://[::1]/f",
    "http://user:pw@93.184.216.34/f", "http:///nohost", "http://0.0.0.0/f",
])
def test_ssrf_blocked(url):
    with pytest.raises(UnsafeURL):
        check_url(url)


def test_public_ip_allowed_and_private_optin(monkeypatch):
    check_url("https://93.184.216.34/feed.xml")
    monkeypatch.setattr(get_settings(), "allow_private_feed_urls", True)
    check_url("http://127.0.0.1:9/feed")


_REAL_CLIENT = httpx.Client  # captured once: monkeypatch replaces httpx.Client itself


def _mock_client(monkeypatch, handler):
    monkeypatch.setattr(fetch_mod.httpx, "Client", lambda **kw: _REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))


def test_redirect_to_private_address_is_blocked(monkeypatch):
    def handler(req):
        if req.url.host == "93.184.216.34":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})
        return httpx.Response(200, content=b"SECRET")
    _mock_client(monkeypatch, handler)
    with pytest.raises(UnsafeURL):
        fetch_mod.fetch("http://93.184.216.34/feed")


def test_fetch_limits_and_errors(monkeypatch):
    _mock_client(monkeypatch, lambda req: httpx.Response(200, content=b"x" * 5000))
    monkeypatch.setattr(get_settings(), "ingest_max_bytes", 1000)
    with pytest.raises(FetchError, match="size"):
        fetch_mod.fetch("http://93.184.216.34/f")
    _mock_client(monkeypatch, lambda req: httpx.Response(404))
    with pytest.raises(FetchError, match="404"):
        fetch_mod.fetch("http://93.184.216.34/f")
    _mock_client(monkeypatch, lambda req: httpx.Response(302, headers={"location": "/again"}))
    with pytest.raises(FetchError, match="redirects"):
        fetch_mod.fetch("http://93.184.216.34/f")


# ---------- feed parsing ----------
def test_parse_rss_strips_html_and_reads_dates():
    xml = ("<rss version='2.0'><channel><item><title>Road <b>closed</b></title><link>http://x/1</link>"
           "<description><![CDATA[<p>Rajpur &amp; <a href='x'>Mussoorie</a> road</p><script>alert(1)</script>]]></description>"
           "<pubDate>Wed, 02 Dec 2026 10:00:00 +0530</pubDate></item></channel></rss>").encode()
    e = parse_feed(xml)[0]
    assert e.title == "Road closed" and e.text == "Rajpur & Mussoorie road" and "alert" not in e.text
    assert e.published == datetime(2026, 12, 2, 4, 30, tzinfo=timezone.utc)


def test_parse_atom():
    xml = ("<feed xmlns='http://www.w3.org/2005/Atom'><entry><title>Bridge repaired</title><id>urn:1</id>"
           "<link rel='alternate' href='http://x/a'/><summary>Work completed</summary>"
           "<updated>2026-12-02T10:00:00Z</updated></entry></feed>").encode()
    e = parse_feed(xml)[0]
    assert (e.guid, e.url, e.text) == ("urn:1", "http://x/a", "Work completed")
    assert e.published == datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)


def test_parse_rejects_malicious_and_invalid_xml():
    bomb = b"<?xml version='1.0'?><!DOCTYPE x [<!ENTITY a 'aaaa'><!ENTITY b '&a;&a;&a;&a;'>]><rss><channel><item><title>&b;</title></item></channel></rss>"
    xxe = b"<?xml version='1.0'?><!DOCTYPE x [<!ENTITY e SYSTEM 'file:///etc/passwd'>]><rss><channel><item><title>&e;</title></item></channel></rss>"
    for bad in (bomb, xxe, b"<rss><channel>", b"not xml at all", b"<html><body/></html>"):
        with pytest.raises(FeedError):
            parse_feed(bad)


# ---------- NLP ----------
def test_language_detection():
    assert detect_language("Heavy rain in Dehradun") == "en"
    assert detect_language("देहरादून में भारी बारिश से सड़कें बंद।") == "hi"
    assert detect_language("Dehradun में heavy बारिश") == "mixed"
    assert detect_language("12345 !!!") == "und" and detect_language("") == "und"


@pytest.mark.parametrize("text,label", [  # synthetic sanity checks, NOT an accuracy measurement
    ("Heavy flood damaged the bridge and many villagers are stranded", "negative"),
    ("Road restored and relief reaches villagers", "positive"),
    ("The review meeting is scheduled for Monday at the secretariat", "neutral"),
    ("The new bridge is not safe", "negative"),
    ("There was no delay in the rescue", "positive"),
    ("सड़क बहाल, लोगों को राहत", "positive"),
    ("भूस्खलन से सड़क बंद, लोग परेशान", "negative"),
    ("बैठक सोमवार को होगी", "neutral"),
])
def test_sentiment_sanity_set(text, label):
    assert score_text(text)[0] == label


def test_c_tfidf_labels_are_distinctive():
    kws = label_clusters({0: ["water supply cut in ward", "water pipeline broken water shortage"],
                          1: ["landslide blocks highway road", "road closed landslide debris road"]})
    assert "water" in kws[0][:2] and "road" in kws[1][:2] and "landslide" in kws[1][:3]
    assert "water" not in kws[1][:2]


# ---------- API: sources, ingestion ----------
def test_source_permissions_and_validation(client, tokens):
    body = {"name": "Local feed", "url": "http://93.184.216.34/rss"}
    for role in (A, S):
        assert client.post(f"{I}/sources", headers=tokens[role], json=body).status_code == 403
    assert client.post(f"{I}/sources", headers=tokens[D], json={**body, "url": "http://127.0.0.1/rss"}).status_code == 422
    assert client.post(f"{I}/sources", headers=tokens[D], json={**body, "url": "http://169.254.169.254/x"}).status_code == 422
    assert client.post(f"{I}/sources", headers=tokens[D], json={**body, "district_id": 999}).status_code == 422
    assert client.post(f"{I}/sources", headers=tokens[D], json=body).status_code == 201
    assert client.post(f"{I}/sources", headers=tokens[D], json=body).status_code == 409
    assert client.post(f"{I}/sources", json=body).status_code == 401


def test_ingest_dedups_records_errors_and_analyses(client, tokens):
    url = "http://93.184.216.34/ingest-a"
    sid = _mk_source(client, tokens[D], url, "Ingest A")
    FEEDS[url] = rss([("Landslide blocks Badrinath highway", "Road closed, pilgrims stranded near Chamoli"),
                      ("Water supply restored in Haridwar", "Relief for residents after repairs completed"),
                      ("देहरादून में बैठक आयोजित", "मुख्य सचिव ने समीक्षा की")])
    assert client.post(f"{I}/sources/{sid}/ingest", headers=tokens[A]).status_code == 403
    r = client.post(f"{I}/sources/{sid}/ingest", headers=tokens[S]).json()
    assert (r["fetched"], r["new"], r["error"]) == (3, 3, None)
    assert client.post(f"{I}/sources/{sid}/ingest", headers=tokens[S]).json()["new"] == 0  # dedup
    posts = client.get(f"{I}/posts?source_id={sid}", headers=tokens[A]).json()
    by = {p["title"]: p for p in posts}
    assert by["Landslide blocks Badrinath highway"]["sentiment"] == "negative"
    assert by["Water supply restored in Haridwar"]["sentiment"] == "positive"
    assert by["देहरादून में बैठक आयोजित"]["language"] == "hi"
    assert {p["sentiment_model"] for p in posts} == {"lexicon-v1"}
    assert len(client.get(f"{I}/posts?source_id={sid}&language=hi", headers=tokens[A]).json()) == 1
    assert len(client.get(f"{I}/posts?source_id={sid}&q=haridwar", headers=tokens[A]).json()) == 1
    assert client.get(f"{I}/posts?sentiment=negative&source_id={sid}", headers=tokens[A]).json()[0]["id"] == by["Landslide blocks Badrinath highway"]["id"]
    # new item on next fetch is picked up
    FEEDS[url] = rss([("Landslide blocks Badrinath highway", "Road closed, pilgrims stranded near Chamoli"), ("Fresh item", "More text")])
    assert client.post(f"{I}/sources/{sid}/ingest", headers=tokens[S]).json()["new"] == 1
    # failure is recorded, not raised
    FEEDS[url] = FetchError("HTTP 503")
    assert client.post(f"{I}/sources/{sid}/ingest", headers=tokens[S]).json()["error"] == "HTTP 503"
    src = next(s for s in client.get(f"{I}/sources", headers=tokens[A]).json() if s["id"] == sid)
    assert src["last_status"] == "error" and src["last_error"] == "HTTP 503"
    FEEDS[url] = b"<html>not a feed</html>"
    assert "Unsupported" in client.post(f"{I}/sources/{sid}/ingest", headers=tokens[S]).json()["error"]


def test_inactive_sources_skipped_by_ingest_all(client, tokens):
    url = "http://93.184.216.34/ingest-b"
    sid = _mk_source(client, tokens[D], url, "Ingest B")
    FEEDS[url] = rss([("Alpha story", "text one"), ("Beta story", "text two")])
    assert client.patch(f"{I}/sources/{sid}", headers=tokens[D], json={"is_active": False}).json()["is_active"] is False
    assert client.patch(f"{I}/sources/{sid}", headers=tokens[S], json={"is_active": True}).status_code == 403
    client.post(f"{I}/ingest-all", headers=tokens[S])
    assert client.get(f"{I}/posts?source_id={sid}", headers=tokens[A]).json() == []
    client.patch(f"{I}/sources/{sid}", headers=tokens[D], json={"is_active": True})
    res = client.post(f"{I}/ingest-all", headers=tokens[S]).json()
    assert any(r["source_id"] == sid and r["new"] == 2 for r in res)


def test_district_scoping_of_posts_and_sources(client, tokens, dist):
    url = "http://93.184.216.34/ddn-only"
    sid = _mk_source(client, tokens[D], url, "DDN feed", district_id=5)
    FEEDS[url] = rss([("Rajpur road closed for repairs", "Dehradun administration notice")])
    assert client.post(f"{I}/sources/{sid}/ingest", headers=dist["hrd_analyst"]).status_code == 403  # analyst
    assert client.post(f"{I}/sources/{sid}/ingest", headers=dist["ddn_officer"]).json()["new"] == 1
    ddn = client.get(f"{I}/posts?source_id={sid}", headers=dist["ddn_analyst"]).json()
    assert len(ddn) == 1 and ddn[0]["district_id"] == 5
    assert client.get(f"{I}/posts?source_id={sid}", headers=dist["hrd_analyst"]).json() == []
    assert client.get(f"{I}/posts/{ddn[0]['id']}", headers=dist["hrd_analyst"]).status_code == 404
    assert sid not in [s["id"] for s in client.get(f"{I}/sources", headers=dist["hrd_analyst"]).json()]
    assert sid in [s["id"] for s in client.get(f"{I}/sources", headers=dist["ddn_analyst"]).json()]
    assert client.post(f"{I}/topics/rebuild", headers=dist["ddn_officer"]).status_code == 403  # state-level only


# ---------- topics ----------
def test_topic_rebuild_clusters_by_theme_within_district(client, tokens):
    water = [(f"Water supply disrupted ward {i}", "Pipeline broken, drinking water shortage, tanker water demanded") for i in range(4)]
    road = [(f"Landslide blocks road section {i}", "Highway road closed by landslide debris, road repair underway") for i in range(4)]
    noise = [("Cricket tournament final tonight", "Stadium crowd expected for the match")]
    url = "http://93.184.216.34/nainital"
    sid = _mk_source(client, tokens[D], url, "Nainital feed", district_id=7)
    FEEDS[url] = rss(water + road + noise)
    assert client.post(f"{I}/sources/{sid}/ingest", headers=tokens[S]).json()["new"] == 9
    r = client.post(f"{I}/topics/rebuild", headers=tokens[S]).json()
    assert r["topics"] >= 2 and r["embedder"] == "hashing-v1"
    topics = [t for t in client.get(f"{I}/topics", headers=tokens[A]).json() if t["district_id"] == 7]
    assert len(topics) == 2 and sorted(t["size"] for t in topics) == [4, 4]
    labels = " | ".join(t["label"] for t in topics)
    assert "water" in labels and "road" in labels
    posts = client.get(f"{I}/posts?source_id={sid}", headers=tokens[A]).json()
    assert sum(p["topic_id"] is None for p in posts) == 1  # the cricket post is noise
    # topics are scoped: another district can't see them
    assert not [t for t in client.get(f"{I}/topics", headers=_login_cached(client, "intel_hrd_an@test.in")).json() if t["district_id"] == 7]
    # idempotent rebuild does not duplicate
    client.post(f"{I}/topics/rebuild", headers=tokens[S])
    assert len([t for t in client.get(f"{I}/topics", headers=tokens[A]).json() if t["district_id"] == 7]) == 2


def _login_cached(client, email):
    r = client.post("/api/v1/auth/login", data={"username": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# ---------- alerts (synthetic timestamps; evaluated far in the future so only these posts count) ----------
def _seed_posts(did, specs, now):
    """specs: list of (hours_ago, sentiment)."""
    with SessionLocal() as db:
        u = db.query(User).first()
        src = Source(name=f"alert-{did}", url=f"http://93.184.216.34/alert-{did}-{now.year}", district_id=did, created_by=u.id)
        db.add(src)
        db.flush()
        for i, (h, sent) in enumerate(specs):
            db.add(Post(source_id=src.id, uid=f"a{did}{i}", title=f"t{i}", text="x", published_at=now - timedelta(hours=h),
                        district_id=did, language="en", sentiment=sent, sentiment_score=0.0, sentiment_model="t"))
        db.commit()


def _alerts_for(did, now, user_district=None):
    with SessionLocal() as db:
        u = User(email="x", full_name="x", hashed_password="x", role=Role.ANALYST, district_id=user_district)
        return [a for a in compute_alerts(db, u, now) if a["district_id"] == did and a["topic_id"] is None]


def test_alert_emerging():
    now = datetime(2031, 1, 1, tzinfo=timezone.utc)
    _seed_posts(1, [(h, "neutral") for h in (1, 2, 3, 4, 5, 6)], now)
    assert [a["kind"] for a in _alerts_for(1, now)] == ["emerging"]


def test_alert_volume_spike_and_negativity():
    now = datetime(2032, 1, 1, tzinfo=timezone.utc)
    base = [(30 + 12 * i, "neutral") for i in range(8)]  # 8 neutral posts over the prior days
    recent = [(h, "negative") for h in (1, 2, 3, 4, 5, 6)]  # 6 negative posts in last 24h
    _seed_posts(2, base + recent, now)
    kinds = {a["kind"] for a in _alerts_for(2, now)}
    assert kinds == {"volume_spike", "negativity"}


def test_no_alert_for_normal_volume_or_too_few_posts():
    now = datetime(2033, 1, 1, tzinfo=timezone.utc)
    _seed_posts(3, [(30 + 12 * i, "neutral") for i in range(14)] + [(2, "neutral"), (10, "neutral")], now)
    assert _alerts_for(3, now) == []
    _seed_posts(4, [(h, "negative") for h in (1, 2, 3)], now)  # below alert_min_posts
    assert _alerts_for(4, now) == []


def test_alerts_respect_district(client, dist):
    now = datetime.now(timezone.utc)
    _seed_posts(9, [(h, "negative") for h in (1, 2, 3, 4, 5, 6)], now)  # Pithoragarh, recent
    mine = client.get(f"{I}/alerts", headers=dist["ddn_analyst"]).json()  # Dehradun user
    assert not [a for a in mine if a["district_id"] == 9]


# ---------- related official sources + summary ----------
def test_related_sources_and_summary(client, tokens):
    r = client.post("/api/v1/knowledge/documents", headers=tokens[S], data={"title": "Water supply advisory"},
                    files={"file": ("w.txt", b"Drinking water supply to ward residents will be restored after pipeline repairs. Tankers are deployed.", "text/plain")})
    assert r.status_code == 201, r.text
    post = client.get(f"{I}/posts?q=Water%20supply%20disrupted", headers=tokens[A]).json()[0]
    rel = client.get(f"{I}/posts/{post['id']}/related-sources", headers=tokens[A]).json()
    assert "not a verdict" in rel["note"] and rel["sources"][0]["title"] == "Water supply advisory"
    s = client.get(f"{I}/summary", headers=tokens[A]).json()
    assert s["posts"] > 0 and set(s["by_sentiment"]) <= {"negative", "neutral", "positive"}
    assert client.get(f"{I}/posts/999999", headers=tokens[A]).status_code == 404
    assert client.get("/api/v1/audit/verify", headers=tokens[D]).json()["ok"] is True


def test_summary_by_district_and_trend(client, tokens, dist):
    now = datetime.now(timezone.utc)
    _seed_posts(11, [(1, "negative"), (2, "negative"), (3, "positive"), (50, "neutral")], now)  # Udham Singh Nagar-ish id 11
    s = client.get(f"{I}/summary?days=7", headers=tokens[A]).json()
    row = next(r for r in s["by_district"] if r["district_id"] == 11)
    assert row["posts"] == 4 and row["negative"] == 2 and row["district"] != "Not assigned"
    assert sum(r["posts"] for r in s["by_district"]) == s["posts"]  # breakdown adds up to the total
    t = client.get(f"{I}/trend?days=5", headers=tokens[A]).json()
    assert t["timezone"] == "IST" and len(t["points"]) == 5 and t["points"][-1]["date"] > t["points"][0]["date"]
    assert sum(p["negative"] for p in t["points"]) >= 2  # zero-filled days, real counts
    assert client.get(f"{I}/trend?days=0", headers=tokens[A]).json()["days"] == 1  # clamped
    mine = client.get(f"{I}/summary", headers=dist["ddn_analyst"]).json()  # Dehradun-bound user must not see district 11
    assert not any(r["district_id"] == 11 for r in mine["by_district"])
