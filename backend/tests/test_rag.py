import io

import pytest
from pypdf import PdfWriter

from app.ai.chunking import chunk_text
from app.ai.llm import LLMUnavailable
from app.api.knowledge import get_llm_dep
from app.core.config import get_settings
from app.main import app
from app.models.user import Role
from tests.conftest import PW, make_user

A, S, D = Role.ANALYST, Role.DEPARTMENT_ADMIN, Role.SUPER_ADMIN
KB = "/api/v1/knowledge"

STATE_DOC = (
    "The Uttarakhand Government has made Char Dham Yatra registration mandatory for all pilgrims. "
    "Registration is free of charge on the official portal. The state helpline number is 1364. "
    "Pilgrims without registration will not be permitted to proceed beyond Rishikesh."
)
DDN_DOC = ("Dehradun district administration has closed Rajpur Road for repairs from 10 June to 15 June. "
           "Traffic is diverted via Mussoorie Road.")


class StubLLM:
    name = "stub:test"

    def __init__(self):
        self.reply, self.calls, self.last_prompt = "", 0, ""

    def generate(self, system, prompt):
        self.calls += 1
        self.last_prompt = prompt
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture(scope="module")
def llm():
    stub = StubLLM()
    app.dependency_overrides[get_llm_dep] = lambda: stub
    yield stub
    app.dependency_overrides.pop(get_llm_dep, None)


def _login(client, email, role, district_id=None):
    make_user(email, role, district_id=district_id)
    r = client.post("/api/v1/auth/login", data={"username": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _upload(client, h, text, title, name="doc.txt", **form):
    return client.post(f"{KB}/documents", headers=h, files={"file": (name, text.encode(), "text/plain")},
                       data={"title": title, **form})


@pytest.fixture(scope="module")
def kb(client, tokens):
    r = _upload(client, tokens[S], STATE_DOC, "Char Dham Yatra Order 2026", source_ref="Gazette 12/2026")
    assert r.status_code == 201, r.text
    ddn_officer = _login(client, "ddn_officer@test.in", S, district_id=5)
    r2 = _upload(client, ddn_officer, DDN_DOC, "Rajpur Road Notice", name="notice.txt")
    assert r2.status_code == 201, r2.text
    return {
        "ddn_officer": ddn_officer, "ddn_analyst": _login(client, "ddn_an2@test.in", A, district_id=5),
        "hrd_analyst": _login(client, "hrd_an2@test.in", A, district_id=6),
        "state_doc": r.json()["id"], "ddn_doc": r2.json()["id"],
    }


# ---------- chunking ----------
def test_chunker_handles_hindi_danda_and_limits_size():
    text = " ".join(f"यह वाक्य संख्या {i} है।" for i in range(200))
    chunks = chunk_text(text, max_chars=300)
    assert len(chunks) > 3 and all(0 < len(c) <= 300 for c in chunks)
    joined = " ".join(chunks)
    assert "संख्या 0 है।" in joined and "संख्या 199 है।" in joined


def test_chunker_hard_splits_giant_sentence_and_handles_empty():
    assert chunk_text("   \n\n  ") == []
    assert all(len(c) <= 100 for c in chunk_text("x" * 450, max_chars=100))


# ---------- ingestion ----------
def test_upload_permissions_and_validation(client, tokens, kb):
    assert _upload(client, tokens[A], "hello world text", "Some title").status_code == 403
    assert _upload(client, tokens[S], STATE_DOC, "Duplicate upload").status_code == 409
    assert _upload(client, tokens[S], "data", "Bad type", name="x.exe").status_code == 415
    assert _upload(client, tokens[S], "   ", "Empty file", name="e.txt").status_code == 422
    assert client.post(f"{KB}/documents", headers=tokens[S], files={"file": ("c.pdf", b"not a pdf", "application/pdf")},
                       data={"title": "Corrupt pdf"}).status_code == 422
    buf = io.BytesIO()
    w = PdfWriter()
    w.add_blank_page(100, 100)
    w.write(buf)
    r = client.post(f"{KB}/documents", headers=tokens[S], files={"file": ("b.pdf", buf.getvalue(), "application/pdf")},
                    data={"title": "Blank scanned pdf"})
    assert r.status_code == 422 and "OCR" in r.json()["detail"]
    assert _upload(client, tokens[S], "unique text for district check", "Bad district", district_id="999").status_code == 422


def test_upload_size_limit(client, tokens, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    assert _upload(client, tokens[S], "anything", "Too big file").status_code == 413


def test_district_officer_pinned_to_own_district(client, kb):
    r = _upload(client, kb["ddn_officer"], "Another dehradun notice about bridges.", "Bridge notice", district_id="6")
    assert r.status_code == 403
    r = _upload(client, kb["ddn_officer"], "Another dehradun notice about bridges.", "Bridge notice")
    assert r.status_code == 201 and r.json()["district_id"] == 5


def test_document_visibility(client, tokens, kb):
    ids = lambda h: {d["id"] for d in client.get(f"{KB}/documents", headers=h).json()}  # noqa: E731
    assert {kb["state_doc"], kb["ddn_doc"]} <= ids(tokens[A])  # state-level sees all
    assert kb["ddn_doc"] in ids(kb["ddn_analyst"]) and kb["state_doc"] in ids(kb["ddn_analyst"])
    assert kb["ddn_doc"] not in ids(kb["hrd_analyst"]) and kb["state_doc"] in ids(kb["hrd_analyst"])


# ---------- search ----------
def test_search_ranks_relevant_doc_first_and_respects_district(client, tokens, kb):
    hits = client.post(f"{KB}/search", headers=tokens[A], json={"query": "Char Dham Yatra registration helpline"}).json()
    assert hits[0]["document_id"] == kb["state_doc"] and hits[0]["above_threshold"]
    hrd = client.post(f"{KB}/search", headers=kb["hrd_analyst"], json={"query": "Rajpur Road closure Dehradun"}).json()
    assert kb["ddn_doc"] not in {h["document_id"] for h in hrd}
    ddn = client.post(f"{KB}/search", headers=kb["ddn_analyst"], json={"query": "Rajpur Road closure Dehradun"}).json()
    assert ddn[0]["document_id"] == kb["ddn_doc"]


def test_status(client, tokens, kb):
    s = client.get(f"{KB}/status", headers=tokens[A]).json()
    assert s["embedder"] == "hashing-v1" and s["semantic"] is False and s["documents"] >= 2
    assert s["chunks_needing_reindex"] == 0


# ---------- generation guardrails ----------
GOOD = "Char Dham Yatra registration is mandatory for all pilgrims [1]. The helpline number is 1364 [1]."
REQ = {"topic": "Char Dham Yatra registration rules", "format": "press_note"}


def test_generate_grounded_draft(client, tokens, kb, llm):
    llm.reply, llm.calls = GOOD, 0
    r = client.post(f"{KB}/generate", headers=tokens[A], json=REQ)
    assert r.status_code == 201, r.text
    d = r.json()["draft"]
    assert d["status"] == "draft" and d["body"] == GOOD and r.json()["model"] == "stub:test"
    assert d["sources"][0]["document_id"] == kb["state_doc"] and d["sources"][0]["source_ref"] == "Gazette 12/2026"
    assert "SOURCES:" in llm.last_prompt and "Char Dham" in llm.last_prompt
    log = [a for a in client.get("/api/v1/audit?action=draft.create&limit=5", headers=tokens[D]).json()
           if a["entity_id"] == str(d["id"])][0]
    assert log["details"]["generated_by"] == "stub:test"
    # Generated drafts go through the normal workflow
    assert client.post(f"/api/v1/drafts/{d['id']}/submit", headers=tokens[A]).status_code == 200


@pytest.mark.parametrize("reply,fragment", [
    ("INSUFFICIENT_SOURCES", "do not contain enough"),
    ("Registration is mandatory for pilgrims.", "no source citations"),
    ("Registration is mandatory [7].", "non-existent source"),
    ("Registration costs 500 rupees [1].", "figures not found"),
])
def test_generate_rejects_ungrounded_output(client, tokens, kb, llm, reply, fragment):
    llm.reply = reply
    r = client.post(f"{KB}/generate", headers=tokens[A], json=REQ)
    assert r.status_code == 422 and fragment in r.json()["detail"]
    refused = client.get("/api/v1/audit?action=kb.generate_refused&limit=1", headers=tokens[D]).json()
    assert refused and fragment in refused[0]["details"]["reason"]


def test_generate_without_relevant_sources_never_calls_llm(client, tokens, kb, llm):
    llm.reply, llm.calls = GOOD, 0
    r = client.post(f"{KB}/generate", headers=tokens[A], json={"topic": "quantum satellite telemetry zebra", "format": "press_note"})
    assert r.status_code == 422 and "No sufficiently relevant" in r.json()["detail"]
    assert llm.calls == 0


def test_generate_respects_district_scope(client, kb, llm):
    llm.reply, llm.calls = "Rajpur Road is closed from 10 June to 15 June [1].", 0
    body = {"topic": "Rajpur Road closure", "format": "whatsapp_bulletin"}
    assert client.post(f"{KB}/generate", headers=kb["hrd_analyst"], json=body).status_code == 422  # can't see DDN doc
    assert llm.calls == 0
    r = client.post(f"{KB}/generate", headers=kb["ddn_analyst"], json=body)
    assert r.status_code == 201 and r.json()["draft"]["district_id"] == 5


def test_generate_strips_chat_preamble(client, tokens, kb, llm):
    llm.reply = 'Here is the draft press note:\n\n"' + GOOD + '"'
    r = client.post(f"{KB}/generate", headers=tokens[A], json=REQ)
    assert r.status_code == 201 and r.json()["draft"]["body"] == GOOD


def test_generate_strips_postamble_and_quotes(client, tokens, kb, llm):
    llm.reply = '"' + GOOD + '"\n\nLet me know if this meets your requirements!'
    r = client.post(f"{KB}/generate", headers=tokens[A], json=REQ)
    assert r.status_code == 201 and r.json()["draft"]["body"] == GOOD


def test_number_check_is_script_independent(client, tokens, kb, llm):
    # Source says 1364; Devanagari digits for the same number must pass, different digits must not.
    llm.reply = "हेल्पलाइन नंबर १३६४ है [1]."
    assert client.post(f"{KB}/generate", headers=tokens[A], json=REQ).status_code == 201
    llm.reply = "हेल्पलाइन नंबर १३६५ है [1]."
    r = client.post(f"{KB}/generate", headers=tokens[A], json=REQ)
    assert r.status_code == 422 and "figures not found" in r.json()["detail"]


def test_generate_llm_failure_is_503(client, tokens, kb, llm):
    llm.reply = LLMUnavailable("Ollama generation failed")
    assert client.post(f"{KB}/generate", headers=tokens[A], json=REQ).status_code == 503


def test_generate_input_validation(client, tokens, kb, llm):
    assert client.post(f"{KB}/generate", headers=tokens[A], json={**REQ, "topic": "x"}).status_code == 422
    assert client.post(f"{KB}/generate", json=REQ).status_code == 401


def test_delete_document_director_only_and_audited(client, tokens, kb):
    r = _upload(client, tokens[S], "Temporary notice about a fair.", "Temp notice")
    i = r.json()["id"]
    assert client.delete(f"{KB}/documents/{i}", headers=tokens[S]).status_code == 403
    assert client.delete(f"{KB}/documents/{i}", headers=tokens[D]).status_code == 204
    assert client.delete(f"{KB}/documents/{i}", headers=tokens[D]).status_code == 404
    assert client.get("/api/v1/audit/verify", headers=tokens[D]).json()["ok"] is True
