import pytest

from app.ai.llm import LLMUnavailable, get_llm
from app.core.config import get_settings
from app.models.user import Role
from app.services import usage

A, S, D = Role.ANALYST, Role.DEPARTMENT_ADMIN, Role.SUPER_ADMIN
API = "/api/v1"


@pytest.fixture()
def restore(client, tokens):
    """Whatever a test changes, put every feature back on and the AI settings back to the environment defaults."""
    yield
    client.put(f"{API}/admin/settings/features", headers=tokens[D], json={"features": {k: True for k in ("ingestion", "generation", "issues", "districts")}})
    from app.core.db import SessionLocal
    from app.models.appsetting import AppSetting
    with SessionLocal() as db:
        row = db.get(AppSetting, "ai")
        if row:
            db.delete(row)
            db.commit()


def total(client, tokens, kind):
    return client.get(f"{API}/admin/usage?days=1", headers=tokens[D]).json()["totals"][kind]


def test_features_default_on_and_visible_to_all(client, tokens):
    f = client.get(f"{API}/features", headers=tokens[A]).json()
    assert f == {"ingestion": True, "generation": True, "issues": True, "districts": True}
    assert client.get(f"{API}/features").status_code == 401


def test_admin_endpoints_are_director_only(client, tokens):
    for role in (A, S):
        assert client.get(f"{API}/admin/settings", headers=tokens[role]).status_code == 403
        assert client.get(f"{API}/admin/usage", headers=tokens[role]).status_code == 403
        assert client.put(f"{API}/admin/settings/features", headers=tokens[role], json={"features": {"issues": False}}).status_code == 403
        assert client.put(f"{API}/admin/settings/ai", headers=tokens[role], json={"llm_provider": "none"}).status_code == 403
    assert client.get(f"{API}/admin/settings").status_code == 401


def test_switching_a_feature_off_is_enforced_by_the_server_and_audited(client, tokens, restore):
    r = client.put(f"{API}/admin/settings/features", headers=tokens[D], json={"features": {"issues": False, "districts": False}})
    assert r.status_code == 200 and {f["key"]: f["enabled"] for f in r.json()["features"]}["issues"] is False
    assert client.get(f"{API}/issues", headers=tokens[A]).status_code == 403
    assert client.post(f"{API}/issues", headers=tokens[A], json={"title": "Disabled module", "post_ids": [1]}).status_code == 403
    assert client.get(f"{API}/districts/overview", headers=tokens[A]).status_code == 403
    assert client.get(f"{API}/features", headers=tokens[A]).json()["issues"] is False
    log = client.get(f"{API}/audit?action=settings.features_update&limit=1", headers=tokens[D]).json()[0]
    assert log["details"]["diff"]["issues"] == {"from": True, "to": False}
    client.put(f"{API}/admin/settings/features", headers=tokens[D], json={"features": {"issues": True, "districts": True}})
    assert client.get(f"{API}/issues", headers=tokens[A]).status_code == 200


def test_ingestion_and_generation_switches(client, tokens, restore):
    client.put(f"{API}/admin/settings/features", headers=tokens[D], json={"features": {"ingestion": False, "generation": False}})
    assert client.post(f"{API}/intel/ingest-all", headers=tokens[S]).status_code == 403
    r = client.post(f"{API}/knowledge/generate", headers=tokens[S], json={"topic": "Char Dham registration rules", "format": "press_note"})
    assert r.status_code == 403 and "switched off" in r.json()["detail"]
    assert client.get(f"{API}/knowledge/search", headers=tokens[S]).status_code in (404, 405)  # unrelated routes unaffected


def test_unknown_feature_rejected(client, tokens):
    r = client.put(f"{API}/admin/settings/features", headers=tokens[D], json={"features": {"teleport": True}})
    assert r.status_code == 422 and "teleport" in r.text


def test_provider_change_rules_and_no_secret_leak(client, tokens, monkeypatch, restore):
    monkeypatch.setattr(get_settings(), "gemini_api_key", "")
    assert client.put(f"{API}/admin/settings/ai", headers=tokens[D], json={"llm_provider": "gemini", "confirm_external": True}).status_code == 422
    monkeypatch.setattr(get_settings(), "gemini_api_key", "SUPER-SECRET-KEY-123")
    r = client.put(f"{API}/admin/settings/ai", headers=tokens[D], json={"llm_provider": "gemini"})
    assert r.status_code == 422 and "Confirm explicitly" in r.text                    # external provider needs explicit consent
    assert client.put(f"{API}/admin/settings/ai", headers=tokens[D], json={"llm_provider": "skynet"}).status_code == 422
    assert client.put(f"{API}/admin/settings/ai", headers=tokens[D], json={"ollama_llm_model": "../etc/passwd"}).status_code == 422
    ok = client.put(f"{API}/admin/settings/ai", headers=tokens[D], json={"llm_provider": "gemini", "confirm_external": True})
    assert ok.status_code == 200
    ai = ok.json()["ai"]
    assert ai["llm_provider"] == "gemini" and ai["sends_data_off_premises"] is True and ai["gemini_key_configured"] is True
    assert "SUPER-SECRET-KEY-123" not in ok.text
    assert client.get(f"{API}/admin/settings", headers=tokens[D]).json()["ai"]["llm_provider"] == "gemini"
    assert client.get(f"{API}/knowledge/status", headers=tokens[A]).json()["llm_provider"] == "gemini"
    log = client.get(f"{API}/audit?action=settings.ai_update&limit=1", headers=tokens[D])
    assert "SUPER-SECRET-KEY-123" not in log.text and log.json()[0]["details"]["external_confirmed"] is True
    back = client.put(f"{API}/admin/settings/ai", headers=tokens[D], json={"llm_provider": "ollama", "ollama_llm_model": "phi3"})
    assert back.json()["ai"]["llm_provider"] == "ollama" and back.json()["ai"]["ollama_llm_model"] == "phi3"


def test_get_llm_uses_overrides_and_never_takes_a_key_from_them(monkeypatch):
    assert get_llm({"llm_provider": "ollama", "ollama_llm_model": "phi3"}).name == "ollama:phi3"
    with pytest.raises(LLMUnavailable):
        get_llm({"llm_provider": "none"})
    monkeypatch.setattr(get_settings(), "gemini_api_key", "")
    with pytest.raises(LLMUnavailable):
        get_llm({"llm_provider": "gemini", "gemini_api_key": "sneaky"})  # a key in overrides is ignored


# ---------- usage ----------
def test_usage_counts_login_search_and_correct_refusals(client, tokens):
    before_login, before_search, before_gen = (total(client, tokens, k)["count"] for k in ("login", "search", "generate"))
    before_gen_errors = total(client, tokens, "generate")["errors"]
    client.post(f"{API}/auth/login", data={"username": "analyst@test.in", "password": "correct-horse-battery"})
    client.post(f"{API}/knowledge/search", headers=tokens[A], json={"query": "water supply"})
    r = client.post(f"{API}/knowledge/generate", headers=tokens[S], json={"topic": "zzzz qqqq xxxx wwww vvvv", "format": "press_note"})
    assert r.status_code == 422  # insufficient evidence: a correct refusal
    after = {k: total(client, tokens, k) for k in ("login", "search", "generate")}
    assert after["login"]["count"] == before_login + 1
    assert after["search"]["count"] == before_search + 1
    assert after["generate"]["count"] == before_gen + 1
    assert after["generate"]["errors"] == before_gen_errors  # a correct refusal is not counted as an error


def test_usage_report_shape_and_privacy(client, tokens):
    u = client.get(f"{API}/admin/usage?days=3", headers=tokens[D]).json()
    assert len(u["daily"]) == 3 and u["timezone"] == "IST" and "no cost is estimated" in u["note"]
    assert {"generate", "search", "ingest", "login"} <= set(u["totals"])
    assert all(set(t) == {"count", "errors", "avg_ms", "p95_ms", "units"} for t in u["totals"].values())
    assert "cost" not in " ".join(u["totals"]["generate"])
    assert client.get(f"{API}/admin/usage?days=999", headers=tokens[D]).json()["days"] == 90  # clamped


def test_metering_failure_never_breaks_the_request():
    class Boom:
        def add(self, _):
            raise RuntimeError("db down")

        def rollback(self):
            pass
    usage.record(Boom(), "search", 1, True, 5)  # must not raise
    with pytest.raises(ValueError):  # track records the failure, then re-raises the original error
        with usage.track(Boom(), "generate", 1):
            raise ValueError("boom")
