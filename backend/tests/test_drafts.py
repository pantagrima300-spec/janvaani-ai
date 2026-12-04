import pytest

from app.models.user import Role
from tests.conftest import PW, make_user

A, S, D = Role.ANALYST, Role.DEPARTMENT_ADMIN, Role.SUPER_ADMIN
BASE = "/api/v1/drafts"
NEW = {"title": "Road closure advisory", "body": "Line one.\nLine two.", "format": "press_note"}


def _login(client, email, role, district_id=None):
    make_user(email, role, district_id=district_id)
    r = client.post("/api/v1/auth/login", data={"username": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def extra(client):
    return {
        "analyst2": _login(client, "analyst2@test.in", A),
        "director2": _login(client, "director2@test.in", D),
        "dehradun_analyst": _login(client, "ddn_analyst@test.in", A, district_id=5),  # DDN
        "haridwar_analyst": _login(client, "hrd_analyst@test.in", A, district_id=6),  # HRD
    }


def _new(client, h, **kw):
    r = client.post(BASE, headers=h, json={**NEW, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _to_pending_approval(client, tokens):
    d = _new(client, tokens[A])
    assert client.post(f"{BASE}/{d['id']}/submit", headers=tokens[A]).status_code == 200
    r = client.post(f"{BASE}/{d['id']}/review", headers=tokens[S], json={"decision": "forward"})
    assert r.status_code == 200 and r.json()["status"] == "pending_approval"
    return d["id"]


def test_full_happy_path(client, tokens):
    d = _new(client, tokens[A])
    i = d["id"]
    assert d["status"] == "draft" and d["version"] == 1
    assert client.get(f"{BASE}/{i}/export", headers=tokens[S]).status_code == 409  # not approved yet
    client.post(f"{BASE}/{i}/submit", headers=tokens[A])
    # Section officer edits during review -> new revision with diff
    r = client.patch(f"{BASE}/{i}", headers=tokens[S], json={"body": "Line one.\nLine 2 fixed.", "expected_version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2
    client.post(f"{BASE}/{i}/review", headers=tokens[S], json={"decision": "forward"})
    r = client.post(f"{BASE}/{i}/approve", headers=tokens[D], json={"decision": "approve", "comment": "OK"})
    assert r.json()["status"] == "approved"
    exp = client.get(f"{BASE}/{i}/export", headers=tokens[S])
    assert exp.status_code == 200 and "Line 2 fixed." in exp.text
    assert client.post(f"{BASE}/{i}/publish", headers=tokens[D]).json()["status"] == "published"
    detail = client.get(f"{BASE}/{i}", headers=tokens[A]).json()
    assert [rv["version"] for rv in detail["revisions"]] == [1, 2]
    assert "-Line two." in detail["revisions"][1]["diff"] and "+Line 2 fixed." in detail["revisions"][1]["diff"]
    actions = [a["action"] for a in client.get("/api/v1/audit?limit=200", headers=tokens[D]).json()
               if a["entity_type"] == "draft" and a["entity_id"] == str(i)]
    assert set(actions) == {"draft.create", "draft.submit", "draft.edit", "draft.review_forward",
                            "draft.approve", "draft.export", "draft.publish"}
    assert client.get("/api/v1/audit/verify", headers=tokens[D]).json()["ok"] is True


def test_roles_enforced(client, tokens, extra):
    d = _new(client, tokens[A])
    i = d["id"]
    assert client.post(f"{BASE}/{i}/submit", headers=extra["analyst2"]).status_code == 403  # not author
    client.post(f"{BASE}/{i}/submit", headers=tokens[A])
    assert client.post(f"{BASE}/{i}/review", headers=tokens[A], json={"decision": "forward"}).status_code == 403
    assert client.post(f"{BASE}/{i}/approve", headers=tokens[S], json={"decision": "approve"}).status_code == 403
    assert client.post(f"{BASE}/{i}/approve", headers=tokens[D], json={"decision": "approve"}).status_code == 409  # wrong state
    assert client.patch(f"{BASE}/{i}", headers=tokens[A], json={"body": "x", "expected_version": 1}).status_code == 403  # locked


def test_return_requires_comment_and_resets(client, tokens):
    d = _new(client, tokens[A])
    i = d["id"]
    client.post(f"{BASE}/{i}/submit", headers=tokens[A])
    assert client.post(f"{BASE}/{i}/review", headers=tokens[S], json={"decision": "return"}).status_code == 422
    r = client.post(f"{BASE}/{i}/review", headers=tokens[S], json={"decision": "return", "comment": "Cite the source"})
    assert r.json()["status"] == "draft" and r.json()["last_comment"] == "Cite the source"
    assert client.patch(f"{BASE}/{i}", headers=tokens[A], json={"title": "New title here", "expected_version": 1}).status_code == 200


def test_director_reject_sends_back(client, tokens):
    i = _to_pending_approval(client, tokens)
    assert client.post(f"{BASE}/{i}/approve", headers=tokens[D], json={"decision": "reject"}).status_code == 422
    r = client.post(f"{BASE}/{i}/approve", headers=tokens[D], json={"decision": "reject", "comment": "Facts unverified"})
    assert r.json()["status"] == "draft" and r.json()["reviewed_by"] is None


def test_separation_of_duties(client, tokens, extra):
    # A director authors a draft; the same director may not approve it.
    d = _new(client, tokens[D])
    i = d["id"]
    client.post(f"{BASE}/{i}/submit", headers=tokens[D])
    assert client.post(f"{BASE}/{i}/review", headers=tokens[D], json={"decision": "forward"}).status_code == 403  # own draft
    client.post(f"{BASE}/{i}/review", headers=tokens[S], json={"decision": "forward"})
    assert client.post(f"{BASE}/{i}/approve", headers=tokens[D], json={"decision": "approve"}).status_code == 403
    assert client.post(f"{BASE}/{i}/approve", headers=extra["director2"], json={"decision": "approve"}).status_code == 200


def test_optimistic_concurrency(client, tokens):
    d = _new(client, tokens[A])
    ok = client.patch(f"{BASE}/{d['id']}", headers=tokens[A], json={"body": "v2", "expected_version": 1})
    stale = client.patch(f"{BASE}/{d['id']}", headers=tokens[A], json={"body": "v3", "expected_version": 1})
    assert ok.status_code == 200 and stale.status_code == 409
    assert client.patch(f"{BASE}/{d['id']}", headers=tokens[A], json={"body": "v2", "expected_version": 2}).status_code == 422  # no-op


def test_district_isolation(client, tokens, extra):
    ddn = client.post(BASE, headers=extra["dehradun_analyst"], json={**NEW, "district_id": 5}).json()
    assert ddn["district_id"] == 5
    # cannot create for another district
    assert client.post(BASE, headers=extra["dehradun_analyst"], json={**NEW, "district_id": 6}).status_code == 403
    # district omitted -> forced to own district
    assert client.post(BASE, headers=extra["dehradun_analyst"], json=NEW).json()["district_id"] == 5
    # other district cannot see it (404, not 403) nor list it
    assert client.get(f"{BASE}/{ddn['id']}", headers=extra["haridwar_analyst"]).status_code == 404
    assert ddn["id"] not in [x["id"] for x in client.get(BASE, headers=extra["haridwar_analyst"]).json()]
    # state-level users see everything
    assert ddn["id"] in [x["id"] for x in client.get(f"{BASE}?limit=200", headers=tokens[S]).json()]
    # state-level draft (no district) is invisible to district-bound users
    st = _new(client, tokens[A])
    assert client.get(f"{BASE}/{st['id']}", headers=extra["dehradun_analyst"]).status_code == 404
    assert client.post(BASE, headers=tokens[A], json={**NEW, "district_id": 999}).status_code == 422


def test_validation_and_auth(client, tokens):
    assert client.post(BASE, json=NEW).status_code == 401
    assert client.post(BASE, headers=tokens[A], json={**NEW, "format": "tweet"}).status_code == 422
    assert client.post(BASE, headers=tokens[A], json={**NEW, "title": "x"}).status_code == 422
    assert client.get(f"{BASE}/99999", headers=tokens[A]).status_code == 404
