import io
import time
from datetime import date, timedelta

from pypdf import PdfReader
from sqlalchemy import text

from app.core.db import SessionLocal
from tests.conftest import disable_audit_guard, enable_audit_guard, owner_session
from app.models.user import Role
from app.services import audit

A, S, D = Role.ANALYST, Role.DEPARTMENT_ADMIN, Role.SUPER_ADMIN
URL = "/api/v1/audit/report.pdf"


def pdf_text(resp) -> str:
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf" and resp.content[:5] == b"%PDF-"
    assert 'attachment; filename="audit-report-' in resp.headers["content-disposition"]
    return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(resp.content)).pages)


def _head_hash() -> str:
    from sqlalchemy import select

    from app.models.audit import AuditLog
    with SessionLocal() as db:
        return db.scalar(select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1))


def test_report_content_and_integrity_verdict(client, tokens):
    head = _head_hash()  # chain head just before generation (the export entry is appended afterwards)
    t = pdf_text(client.get(URL, headers=tokens[D]))
    assert "Audit Trail Compliance Report" in t and "Information & Public Relations Department" in t
    assert "VERIFIED" in t and "unbroken chain" in t
    assert "auth.login" in t and "Summary by action" in t and "Page 1 of" in t
    assert "super_admin" in t  # generated-by line carries the actor's role
    assert head in "".join(t.split())  # full 64-hex head hash is printed in the report (whitespace/wrap ignored)


def test_report_access_control(client, tokens):
    assert client.get(URL).status_code == 401
    for role in (A, S):
        assert client.get(URL, headers=tokens[role]).status_code == 403


def test_filters(client, tokens):
    t = pdf_text(client.get(URL, params={"action": "user.create"}, headers=tokens[D]))
    assert "user.create" in t and "auth.login" not in t.split("4. Entries")[1]
    old = pdf_text(client.get(URL, params={"date_from": "2000-01-01", "date_to": "2000-01-02"}, headers=tokens[D]))
    assert "No entries match the filters" in old and "0 of 0 matching" in old
    today = date.today()
    cur = pdf_text(client.get(URL, params={"date_from": str(today - timedelta(days=1)), "date_to": str(today + timedelta(days=1))}, headers=tokens[D]))
    assert "auth.login" in cur
    assert client.get(URL, params={"date_from": "2026-12-05", "date_to": "2026-12-01"}, headers=tokens[D]).status_code == 422
    assert client.get(URL, params={"date_from": "not-a-date"}, headers=tokens[D]).status_code == 422


def test_truncation_is_declared(client, tokens):
    t = pdf_text(client.get(URL, params={"limit": 2}, headers=tokens[D]))
    assert "TRUNCATED" in t


def test_export_is_itself_audited(client, tokens):
    client.get(URL, params={"action": "auth.login"}, headers=tokens[D])
    ex = client.get("/api/v1/audit?action=audit.export&limit=1", headers=tokens[D]).json()[0]
    assert ex["entity_type"] == "audit_report" and ex["details"]["action"] == "auth.login" and ex["user_id"]


def test_non_latin_text_does_not_break_report(client, tokens):
    r = client.post("/api/v1/knowledge/documents", headers=tokens[S], data={"title": "चारधाम आदेश", "language": "hi"},
                    files={"file": ("h.txt", "चारधाम यात्रा पंजीकरण अनिवार्य है।".encode(), "text/plain")})
    assert r.status_code == 201, r.text
    t = pdf_text(client.get(URL, params={"action": "kb.document_add"}, headers=tokens[D]))
    assert "u091a" in t  # Devanagari shown as \uXXXX escapes rather than missing-glyph boxes


def test_large_report_is_reasonably_fast(client, tokens):
    with SessionLocal() as db:
        for i in range(1200):
            audit.record(db, "load.test", None, "x", i, "127.0.0.1", {"i": i, "note": "synthetic entry for report load test"})
        db.commit()
    start = time.time()
    r = client.get(URL, params={"action": "load.test", "limit": 1200}, headers=tokens[D])
    assert r.status_code == 200 and time.time() - start < 20
    assert len(PdfReader(io.BytesIO(r.content)).pages) > 10  # multi-page, header repeats


def test_report_flags_a_tampered_chain(client, tokens):
    with owner_session() as db:
        original = db.execute(text("SELECT action FROM audit_logs WHERE id=3")).scalar()
        disable_audit_guard(db)
        db.execute(text("UPDATE audit_logs SET action='forged' WHERE id=3"))
        db.commit()
    try:
        t = pdf_text(client.get(URL, params={"limit": 5}, headers=tokens[D]))
        assert "FAILED" in t and "broken at entry #3" in t
    finally:  # always restore the shared test DB
        with owner_session() as db:
            db.execute(text("UPDATE audit_logs SET action=:a WHERE id=3"), {"a": original})
            enable_audit_guard(db)
            db.commit()
    assert client.get("/api/v1/audit/verify", headers=tokens[D]).json()["ok"] is True
