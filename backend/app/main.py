import logging
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.accounts import router as accounts_router
from app.api.admin import router as admin_router
from app.api.drafts import router as drafts_router
from app.api.intel import router as intel_router
from app.api.issues import router as issues_router
from app.api.knowledge import router as knowledge_router
from app.api.routes import router
from app.core.config import get_settings
from app.core.db import engine

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("janvaani")

_docs = settings.docs_enabled
app = FastAPI(title=settings.app_name, version="0.2.0",
              description="Public communication & governance intelligence platform (IPRD Uttarakhand).",
              docs_url="/docs" if _docs else None, redoc_url="/redoc" if _docs else None,
              openapi_url="/openapi.json" if _docs else None)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["Authorization", "Content-Type"])

_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


def _harden(resp: Response, path: str) -> Response:
    h = resp.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "no-referrer")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if not path.startswith(_DOC_PATHS):  # Swagger UI needs inline script/CDN assets
        h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    if path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
    if settings.environment == "production":  # only meaningful over HTTPS, which the reverse proxy terminates
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return resp


@app.middleware("http")
async def security_headers(request: Request, call_next) -> Response:
    return _harden(await call_next(request), request.url.path)


app.include_router(router)
app.include_router(accounts_router)
app.include_router(drafts_router)
app.include_router(knowledge_router)
app.include_router(intel_router)
app.include_router(issues_router)
app.include_router(admin_router)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> JSONResponse:
    """Details go to the log only; the client never sees a stack trace, SQL or file path."""
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return _harden(JSONResponse({"detail": "Internal server error"}, status_code=500), request.url.path)


@app.get("/health", tags=["system"])
def health():
    """Liveness + database reachability. Deliberately reveals nothing else."""
    with engine.connect() as c:
        c.execute(text("SELECT 1"))
    return {"status": "ok", "environment": settings.environment}


def _migration_state() -> tuple[str | None, str | None]:
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    with engine.connect() as c:
        current = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
    return current, head


@app.get("/ready", tags=["system"])
def ready():
    """Readiness: database reachable AND migrated to the code's head revision. 503 otherwise."""
    try:
        current, head = _migration_state()
    except Exception:  # noqa: BLE001 - any failure means "not ready"; details go to the log, not the client
        log.exception("readiness check failed")
        return JSONResponse({"status": "unavailable"}, status_code=503)
    if current != head:
        log.error("schema at %s but code expects %s; run `alembic upgrade head`", current, head)
        return JSONResponse({"status": "migrations_pending"}, status_code=503)
    return {"status": "ready"}
