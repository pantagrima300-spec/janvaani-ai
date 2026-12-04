import secrets
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_db_url(url: str) -> str:
    """Managed providers (Supabase, Heroku...) hand out postgres:// or postgresql:// URLs, which SQLAlchemy would
    resolve to psycopg2. This project uses psycopg 3, so those prefixes are rewritten to postgresql+psycopg://."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "JanVaani AI"
    environment: str = "development"  # development | test | production
    database_url: str = "sqlite:///./janvaani.db"
    # Used ONLY by Alembic (schema owner role). The running app must use DATABASE_URL with the restricted role
    # (deploy/db/roles.sql). Empty = migrations use DATABASE_URL (development / SQLite).
    migration_database_url: str = ""
    # Key for the audit-chain MAC (app/services/audit.py). REQUIRED in production, must differ from SECRET_KEY, and must never be
    # given to the database role. Old keys stay valid for verification via AUDIT_HMAC_KEYS_PREVIOUS (comma separated) after rotation.
    audit_hmac_key: str = ""
    audit_hmac_keys_previous: str = ""
    secret_key: str = ""  # REQUIRED in production; no default secret is shipped
    access_token_minutes: int = 60
    jwt_algorithm: str = "HS256"
    cors_origins: str = "http://localhost:3000"
    log_level: str = "INFO"
    enable_api_docs: bool | None = None  # None = on except in production (/docs, /redoc, /openapi.json)
    login_max_failures: int = 5  # per (client IP, email) within the window
    login_ip_max_failures: int = 30  # per client IP within the window (password spraying)
    login_window_seconds: int = 900

    # --- AI / RAG (all optional; the app degrades gracefully when unavailable) ---
    embedding_backend: str = "auto"  # auto | ollama | hashing
    ollama_url: str = "http://localhost:11434"
    ollama_embed_model: str = "bge-m3"  # run: ollama pull bge-m3
    llm_provider: str = "ollama"  # ollama | gemini | none
    ollama_llm_model: str = "llama3"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    llm_timeout_seconds: float = 120.0
    rag_top_k: int = 5
    rag_min_score: float | None = None  # None = per-embedder default (uncalibrated; tune on real data)
    max_upload_mb: int = 10

    # --- Ingestion / NLP ---
    allow_private_feed_urls: bool = False  # SSRF guard; only enable on an isolated dev machine
    ingest_timeout_seconds: float = 15.0
    ingest_max_bytes: int = 5 * 1024 * 1024
    cluster_window_days: int = 7
    cluster_min_samples: int = 3
    cluster_eps: float | None = None  # cosine distance; None = per-embedder default (uncalibrated)
    alert_window_hours: int = 24
    alert_baseline_days: int = 7
    alert_min_posts: int = 5
    alert_volume_ratio: float = 3.0  # recent count vs baseline expectation
    alert_negative_delta: float = 0.25  # rise in negative share vs baseline

    @model_validator(mode="after")
    def _check_secret(self) -> "Settings":
        self.database_url = normalize_db_url(self.database_url)
        self.migration_database_url = normalize_db_url(self.migration_database_url)
        if not self.secret_key:
            if self.environment == "production":
                raise ValueError("SECRET_KEY must be set in production")
            # Dev/test only: ephemeral key, tokens become invalid after restart.
            self.secret_key = secrets.token_urlsafe(48)
        elif self.environment == "production" and len(self.secret_key) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters")
        if self.environment == "production":
            if len(self.audit_hmac_key) < 32:
                raise ValueError("AUDIT_HMAC_KEY must be set (at least 32 characters) in production")
            if self.audit_hmac_key == self.secret_key:
                raise ValueError("AUDIT_HMAC_KEY must differ from SECRET_KEY")
        return self

    @property
    def docs_enabled(self) -> bool:
        return self.enable_api_docs if self.enable_api_docs is not None else self.environment != "production"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
