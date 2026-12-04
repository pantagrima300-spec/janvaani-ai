import argparse

from app.models.user import Role
from tests.test_report import URL, pdf_text

D, S, A = Role.SUPER_ADMIN, Role.DEPARTMENT_ADMIN, Role.ANALYST
V, ANCHOR = "/api/v1/audit/verify", "/api/v1/audit/anchor"


def test_anchor_is_director_only(client, tokens):
    for role in (S, A):
        assert client.get(ANCHOR, headers=tokens[role]).status_code == 403
        assert client.get(V, params={"anchor": "1:" + "a" * 64}, headers=tokens[role]).status_code == 403
    assert client.get(ANCHOR).status_code == 401


def test_anchor_then_verify_with_it(client, tokens):
    a = client.get(ANCHOR, headers=tokens[D]).json()
    assert a["anchor"] and a["entries"] > 0 and "cannot edit" in a["note"]
    r = client.get(V, params={"anchor": a["anchor"]}, headers=tokens[D]).json()
    assert r["ok"] is True and r["anchor_status"] == "ok" and r["keyed_entries"] > 0
    # the log keeps growing: an older anchor stays valid
    client.get(V, headers=tokens[D])
    client.post("/api/v1/auth/login", data={"username": "nobody@test.in", "password": "x"})  # writes an audit entry
    assert client.get(V, params={"anchor": a["anchor"]}, headers=tokens[D]).json()["anchor_status"] == "ok"


def test_wrong_or_missing_anchor_is_reported(client, tokens):
    r = client.get(V, params={"anchor": "1:" + "0" * 64}, headers=tokens[D]).json()
    assert r["ok"] is False and r["anchor_status"] == "mismatch"
    r = client.get(V, params={"anchor": "999999999:" + "0" * 64}, headers=tokens[D]).json()
    assert r["ok"] is False and r["anchor_status"] == "missing" and "removed" in r["reason"]


def test_malformed_anchor_is_rejected(client, tokens):
    for bad in ("garbage", "1:short", "1:" + "G" * 64, "a:" + "0" * 64):
        assert client.get(V, params={"anchor": bad}, headers=tokens[D]).status_code == 422


def test_report_contains_anchor_and_keyed_counts(client, tokens):
    t = pdf_text(client.get(URL, params={"limit": 5}, headers=tokens[D]))
    assert "Anchor to record outside the database" in t and "keyed MAC" in t


def test_cli_anchor_and_verify(capsys):
    from app import cli

    assert cli.audit_anchor(argparse.Namespace()) == 0
    anchor = capsys.readouterr().out.strip().splitlines()[0]
    assert cli.audit_verify(argparse.Namespace(anchor=anchor)) == 0
    assert cli.audit_verify(argparse.Namespace(anchor="1:" + "0" * 64)) == 1
    assert cli.audit_verify(argparse.Namespace(anchor="nonsense")) == 2
