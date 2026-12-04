"""Production preflight: refuse to go live with an unsafe configuration.

Usage:  python scripts/preflight.py --env-file .env.production
Exit code 0 = no blocking problem found, 1 = at least one FAIL. Standard library only; prints no secret values.
It checks configuration text, not the running system: passing it does not prove the deployment works.
"""
from __future__ import annotations

import argparse
import os
import sys
from urllib.parse import urlparse

PLACEHOLDER_MARKERS = ("change_me", "changeme", "example", "placeholder")
PLACEHOLDER_PREFIXES = ("your_", "xxx")  # anchored: a random secret may legitimately contain these letters in the middle
WEAK_SECRETS = {"secret", "password", "admin", "123456", "test", "dev", "development"}


def parse_env(path: str) -> dict[str, str]:
    out: dict[str, str] = {}
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.split(" #", 1)[0].strip().strip("'\"")
            out[k.strip()] = v
    return out


def _placeholder(v: str) -> bool:
    low = v.lower()
    return any(m in low for m in PLACEHOLDER_MARKERS) or low.startswith(PLACEHOLDER_PREFIXES)


def _weak(v: str) -> str | None:
    if len(v) < 32:
        return "shorter than 32 characters"
    if v.lower() in WEAK_SECRETS or len(set(v)) < 8:
        return "low-entropy value"
    if _placeholder(v):
        return "still a placeholder"
    return None


def check(env: dict[str, str]) -> list[tuple[str, str, str]]:
    """Return (level, name, message); level is FAIL or WARN."""
    r: list[tuple[str, str, str]] = []
    fail = lambda n, m: r.append(("FAIL", n, m))  # noqa: E731
    warn = lambda n, m: r.append(("WARN", n, m))  # noqa: E731

    if env.get("ENVIRONMENT", "production") != "production":
        fail("ENVIRONMENT", "must be 'production' (compose sets it; an env file saying otherwise is a mistake)")

    key = env.get("SECRET_KEY", "")
    if not key:
        fail("SECRET_KEY", "missing")
    elif (why := _weak(key)):
        fail("SECRET_KEY", why)

    ak = env.get("AUDIT_HMAC_KEY", "")
    if not ak:
        fail("AUDIT_HMAC_KEY", "missing (signs audit entries; without it a database-level forger could append valid-looking entries)")
    elif (why := _weak(ak)):
        fail("AUDIT_HMAC_KEY", why)
    elif ak == key:
        fail("AUDIT_HMAC_KEY", "must differ from SECRET_KEY")

    pw = env.get("POSTGRES_PASSWORD", "")
    if not pw:
        fail("POSTGRES_PASSWORD", "missing")
    elif len(pw) < 20 or _placeholder(pw):
        fail("POSTGRES_PASSWORD", "shorter than 20 characters or still a placeholder")
    elif any(c in pw for c in "@:/?#%& \"'"):
        fail("POSTGRES_PASSWORD", "contains characters that break DATABASE_URL; use URL-safe characters")

    app_pw = env.get("APP_DB_PASSWORD", "")
    if not app_pw:
        fail("APP_DB_PASSWORD", "missing (password of the restricted janvaani_app role, see deploy/db/roles.sql)")
    elif len(app_pw) < 20 or _placeholder(app_pw):
        fail("APP_DB_PASSWORD", "shorter than 20 characters or still a placeholder")
    elif any(c in app_pw for c in "@:/?#%& \"'"):
        fail("APP_DB_PASSWORD", "contains characters that break DATABASE_URL; use URL-safe characters")
    elif app_pw == pw:
        fail("APP_DB_PASSWORD", "must differ from POSTGRES_PASSWORD (the owner role)")

    db = env.get("DATABASE_URL")
    if db is not None:  # only present when someone overrides the compose-built URL
        if db.startswith("sqlite"):
            fail("DATABASE_URL", "SQLite is development-only")
        elif not db.startswith("postgresql+psycopg://"):
            fail("DATABASE_URL", "expected postgresql+psycopg://")
        elif "owner" in urlparse(db.replace("postgresql+psycopg", "postgresql", 1)).username.lower() if urlparse(db.replace("postgresql+psycopg", "postgresql", 1)).username else False:
            fail("DATABASE_URL", "the running app must use the restricted role, not the owner")
        elif "supabase" in db.lower():
            warn("DATABASE_URL", "points at Supabase: confirm this is intended and is NOT a database holding data you cannot lose")

    origin = env.get("PUBLIC_ORIGIN", "") or env.get("CORS_ORIGINS", "")
    if not origin:
        fail("PUBLIC_ORIGIN", "missing")
    for o in [x.strip() for x in origin.split(",") if x.strip()]:
        u = urlparse(o)
        if o == "*" or "*" in o:
            fail("PUBLIC_ORIGIN", "wildcard origin")
        elif u.scheme != "https":
            fail("PUBLIC_ORIGIN", f"{o!r} is not https")
        elif _placeholder(o) or (u.hostname or "").endswith((".invalid", "localhost")):
            fail("PUBLIC_ORIGIN", f"{o!r} is a placeholder or local host")
        elif u.path not in ("", "/"):
            warn("PUBLIC_ORIGIN", "should be an origin without a path")

    if env.get("ENABLE_API_DOCS", "").lower() in ("1", "true", "yes", "on"):
        fail("ENABLE_API_DOCS", "public API docs must stay off in production")
    if env.get("ALLOW_PRIVATE_FEED_URLS", "").lower() in ("1", "true", "yes", "on"):
        fail("ALLOW_PRIVATE_FEED_URLS", "disables the SSRF guard")
    if env.get("FORWARDED_ALLOW_IPS", "") == "*":
        fail("FORWARDED_ALLOW_IPS", "'*' lets any client spoof its IP")

    if env.get("LLM_PROVIDER", "").lower() == "gemini":
        warn("LLM_PROVIDER", "gemini sends prompt text to Google: needs a documented data-handling decision")
        if not env.get("GEMINI_API_KEY"):
            warn("GEMINI_API_KEY", "provider is gemini but no key is set (the app will report 'not configured')")
    if env.get("EMBEDDING_BACKEND", "auto") == "hashing":
        warn("EMBEDDING_BACKEND", "hashing is a lexical fallback, not semantic retrieval")
    if env.get("ACCESS_TOKEN_MINUTES") and int(env["ACCESS_TOKEN_MINUTES"] or 0) > 480:
        warn("ACCESS_TOKEN_MINUTES", "long-lived tokens; there is no revocation")
    return r


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--env-file", help="env file to check; default: current process environment")
    a = ap.parse_args(argv)
    try:
        env = parse_env(a.env_file) if a.env_file else dict(os.environ)
    except OSError as e:
        print(f"cannot read env file: {e.strerror}", file=sys.stderr)
        return 2
    results = check(env)
    for level, name, msg in results:
        print(f"{level:4}  {name}: {msg}")
    fails = sum(1 for lv, *_ in results if lv == "FAIL")
    print(f"\n{fails} blocking problem(s), {len(results) - fails} warning(s). This checks configuration text only.")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
