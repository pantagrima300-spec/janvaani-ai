"""Database-backed runtime settings (feature switches and AI provider choice) for this installation.

What is deliberately NOT stored here: secrets. API keys stay in the server environment; this module only reports whether
one is configured. The embedding model is not switchable at runtime either (changing it invalidates stored vectors).
Values apply to the whole installation; there is no per-organisation scoping (see docs/TENANCY_DESIGN.md).
"""
import re

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.models.appsetting import AppSetting

FEATURES: dict[str, str] = {
    "ingestion": "Fetch public posts from configured feeds",
    "generation": "AI-assisted draft generation from official documents",
    "issues": "Issue tracking and priority queue",
    "districts": "District overview pages",
}
LLM_PROVIDERS = ("ollama", "gemini", "none")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-]{0,79}$")  # no '/', so a model name cannot alter a URL path


def _get(db: Session, key: str) -> dict:
    row = db.get(AppSetting, key)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def _put(db: Session, key: str, value: dict, user_id: int | None) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value, updated_by=user_id))
    else:
        row.value, row.updated_by = value, user_id


def get_features(db: Session) -> dict[str, bool]:
    stored = _get(db, "features")
    return {k: bool(stored.get(k, True)) for k in FEATURES}  # everything is on unless an administrator turned it off


def set_features(db: Session, changes: dict[str, bool], user_id: int | None) -> dict:
    unknown = set(changes) - set(FEATURES)
    if unknown:
        raise HTTPException(422, f"Unknown feature(s): {', '.join(sorted(unknown))}")
    before = get_features(db)
    after = {**before, **changes}
    _put(db, "features", after, user_id)
    return {k: {"from": before[k], "to": after[k]} for k in FEATURES if before[k] != after[k]}


def feature(name: str):
    """Route dependency: 403 while the module is switched off. Enforced on the server, not only hidden in the menu."""
    def check(db: Session = Depends(get_db)) -> None:
        if not get_features(db).get(name, True):
            raise HTTPException(403, "This module has been switched off by an administrator")
    return check


def ai_overrides(db: Session) -> dict:
    return _get(db, "ai")


def effective_ai(db: Session) -> dict:
    s, o = get_settings(), ai_overrides(db)
    provider = o.get("llm_provider", s.llm_provider)
    return {
        "llm_provider": provider,
        "ollama_llm_model": o.get("ollama_llm_model", s.ollama_llm_model),
        "gemini_model": o.get("gemini_model", s.gemini_model),
        "gemini_key_configured": bool(s.gemini_api_key),  # the key itself is never returned
        "sends_data_off_premises": provider == "gemini",
        "overridden": sorted(o),
    }


def set_ai(db: Session, body: dict, user_id: int | None) -> dict:
    """body keys: llm_provider, ollama_llm_model, gemini_model, confirm_external. Returns a diff for the audit log."""
    before = effective_ai(db)
    new = dict(ai_overrides(db))
    if body.get("llm_provider") is not None:
        p = body["llm_provider"]
        if p not in LLM_PROVIDERS:
            raise HTTPException(422, f"llm_provider must be one of {', '.join(LLM_PROVIDERS)}")
        if p == "gemini":
            if not get_settings().gemini_api_key:
                raise HTTPException(422, "GEMINI_API_KEY is not set on the server; set it in the server environment first")
            if body.get("confirm_external") is not True and before["llm_provider"] != "gemini":
                raise HTTPException(422, "Gemini sends prompts and retrieved document text to Google. "
                                         "Confirm explicitly (confirm_external=true) that this is permitted.")
        new["llm_provider"] = p
    for k in ("ollama_llm_model", "gemini_model"):
        if body.get(k) is not None:
            if not MODEL_RE.match(body[k]):
                raise HTTPException(422, f"{k} has invalid characters")
            new[k] = body[k]
    _put(db, "ai", new, user_id)
    db.flush()
    after = effective_ai(db)
    return {k: {"from": before[k], "to": after[k]} for k in ("llm_provider", "ollama_llm_model", "gemini_model") if before[k] != after[k]}
