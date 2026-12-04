"""Static consistency check of the deployment files (compose, nginx, Dockerfiles, env example).

Usage:  python scripts/check_deploy.py            (needs PyYAML, which ships with uvicorn[standard] in the backend venv)
Exit 0 = every check passed, 1 = at least one failed.

THIS IS NOT `docker compose config` OR `nginx -t`. It parses the files and checks the security properties this project claims
(only the proxy publishes ports, the app never gets the owner credential, secrets are placeholders, nginx upstreams match services...).
It cannot prove that images build, containers start, networks isolate, or nginx accepts its config.
"""
from __future__ import annotations

import ipaddress
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("PyYAML is required: run with the backend venv (backend\\.venv\\Scripts\\python scripts\\check_deploy.py)")

ROOT = Path(__file__).resolve().parents[1]


def _nets(svc: dict) -> dict:
    n = svc.get("networks", {})
    return n if isinstance(n, dict) else {k: {} for k in n}


def _env(svc: dict) -> dict:
    e = svc.get("environment", {})
    if isinstance(e, list):
        return dict(x.split("=", 1) for x in e if "=" in x)
    return e or {}


def check(root: Path = ROOT) -> list[tuple[bool, str]]:
    out: list[tuple[bool, str]] = []

    def ok(cond: bool, msg: str) -> None:
        out.append((bool(cond), msg))

    compose_text = (root / "docker-compose.yml").read_text(encoding="utf-8")
    c = yaml.safe_load(compose_text)
    svcs, nets = c["services"], c.get("networks", {})
    env_example = (root / ".env.production.example").read_text(encoding="utf-8")
    nginx = (root / "deploy" / "nginx.conf").read_text(encoding="utf-8")

    # --- exposure ---
    published = [n for n, s in svcs.items() if s.get("ports")]
    ok(published == ["proxy"], f"only 'proxy' publishes ports (found: {published})")
    ok(set(_nets(svcs["db"])) == {"data"} and nets.get("data", {}).get("internal") is True, "db is only on the internal 'data' network")
    ok(nets.get("app", {}).get("internal") is True and "app" not in _nets(svcs["db"]), "'app' network is internal and the db is not on it")
    ok("data" not in _nets(svcs["frontend"]) and "data" not in _nets(svcs["proxy"]), "frontend and proxy cannot reach the database network")
    ok("egress" not in _nets(svcs["db"]) and "egress" not in _nets(svcs["frontend"]), "db and frontend have no outbound network")

    # --- credentials ---
    be, mg = _env(svcs["backend"]), _env(svcs["migrate"])
    ok("janvaani_app" in be.get("DATABASE_URL", "") and "owner" not in be.get("DATABASE_URL", ""), "backend connects as the restricted role")
    ok("POSTGRES_PASSWORD" not in str(be), "backend never receives the owner password")
    ok("janvaani_owner" in mg.get("DATABASE_URL", ""), "migrate uses the owner role")
    ok("AUDIT_HMAC_KEY" not in mg and "SECRET_KEY" not in mg and mg.get("ENVIRONMENT") != "production",
       "migrate (holds the owner credential) does not hold the audit key or session secret")
    ok("AUDIT_HMAC_KEY" in be and "SECRET_KEY" in be, "backend receives SECRET_KEY and AUDIT_HMAC_KEY")
    ok(svcs["migrate"].get("profiles") == ["tools"], "migrate only runs on demand (profile 'tools')")
    ok(be.get("ENVIRONMENT") == "production", "backend runs with ENVIRONMENT=production")
    literal = [m for m in re.findall(r"(?im)^\s*[A-Z_]*(?:PASSWORD|SECRET|KEY)[A-Z_]*:\s*(\S+)", compose_text) if not m.startswith("${")]
    ok(not literal, f"no literal secrets in docker-compose.yml (found: {literal})")

    # --- hardening ---
    for n in ("backend", "frontend", "migrate"):
        s = svcs[n]
        ok(s.get("read_only") is True and s.get("cap_drop") == ["ALL"] and "no-new-privileges:true" in s.get("security_opt", []),
           f"{n}: read-only root fs, cap_drop ALL, no-new-privileges")
    ok(svcs["proxy"].get("cap_drop") == ["ALL"] and "no-new-privileges:true" in svcs["proxy"].get("security_opt", []), "proxy: cap_drop ALL (+ minimal add), no-new-privileges")
    ok("healthcheck" in svcs["db"] and "healthcheck" in svcs["backend"], "db and backend have healthchecks")

    # --- variables referenced vs documented ---
    needed = set(re.findall(r"\$\{([A-Z_]+):\?", compose_text))
    documented = set(re.findall(r"(?m)^([A-Z_]+)=", env_example))
    ok(needed <= documented, f"every required compose variable is in .env.production.example (missing: {sorted(needed - documented)})")
    secrets_in_example = re.findall(r"(?m)^(?:SECRET_KEY|POSTGRES_PASSWORD|APP_DB_PASSWORD|AUDIT_HMAC_KEY|GEMINI_API_KEY)=(.*)$", env_example)
    ok(all(v == "" or "CHANGE_ME" in v for v in secrets_in_example), "env example holds only placeholders for secrets")

    # --- proxy address trust ---
    fwd = be.get("FORWARDED_ALLOW_IPS", "")
    px = _nets(svcs["proxy"]).get("app", {}).get("ipv4_address")
    subnet = (nets.get("app", {}).get("ipam", {}).get("config") or [{}])[0].get("subnet")
    ok(fwd == px and fwd not in ("", "*"), f"FORWARDED_ALLOW_IPS equals the proxy's fixed address ({fwd} vs {px})")
    ok(px and subnet and ipaddress.ip_address(px) in ipaddress.ip_network(subnet), "proxy address lies inside the app subnet")

    # --- Dockerfiles ---
    for name in ("backend", "frontend"):
        df = (root / name / "Dockerfile").read_text(encoding="utf-8")
        final = df.split("\nFROM ")[-1]
        ok(re.search(r"(?m)^USER\s+(?!root\b)\S+", final) is not None, f"{name}/Dockerfile final stage runs as a non-root user")
        ok((root / name / ".dockerignore").exists() and ".env" in (root / name / ".dockerignore").read_text(encoding="utf-8"), f"{name}/.dockerignore excludes .env files")
    bdf = (root / "backend" / "Dockerfile").read_text(encoding="utf-8")
    ok("--proxy-headers" in bdf and "COPY alembic" in bdf and "COPY app" in bdf, "backend image copies app + alembic and trusts proxy headers")
    ok("psycopg" in (root / "backend" / "requirements.txt").read_text(encoding="utf-8"), "requirements.txt pins the PostgreSQL driver")

    # --- nginx (lint only; `nginx -t` is the real check) ---
    ok(nginx.count("{") == nginx.count("}"), "nginx.conf braces balance")
    code = [re.sub(r"\s+#.*$", "", ln).strip() for ln in nginx.splitlines()]
    bad_semi = [ln for ln in code if ln and not ln.startswith("#") and not ln.endswith((";", "{", "}"))]
    ok(not bad_semi, f"nginx directives end with ';' (offenders: {bad_semi[:3]})")
    upstreams = set(re.findall(r"proxy_pass http://([a-z0-9_-]+):(\d+)", nginx))
    ok({h for h, _ in upstreams} <= set(svcs), f"nginx upstream hosts are compose services ({sorted(h for h, _ in upstreams)})")
    ok(("backend", "8000") in upstreams and ("frontend", "3000") in upstreams, "nginx routes to backend:8000 and frontend:3000")
    ok("return 301 https://" in nginx and "listen 443 ssl" in nginx, "HTTP redirects to HTTPS and 443 uses TLS")
    ok("ssl_protocols TLSv1.2 TLSv1.3" in nginx and "ssl_session_tickets off" in nginx, "TLS 1.2+ only, session tickets off")
    mounts = " ".join(svcs["proxy"].get("volumes", []))
    ok("/etc/nginx/certs" in mounts and all(f"/etc/nginx/certs/{f}" in nginx for f in ("fullchain.pem", "privkey.pem")), "nginx cert paths match the compose mount")
    ok("X-Forwarded-For $client_ip" in nginx and "$proxy_add_x_forwarded_for" not in nginx, "X-Forwarded-For is overwritten, not appended")
    ok(re.search(r"location ~ \^/\(health\|ready\)\$ \{ return 404; \}", nginx) is not None, "/health and /ready are not public")
    ok("client_max_body_size" in nginx, "upload size limit set in nginx")
    return out


def main() -> int:
    res = check()
    for passed, msg in res:
        print(("PASS  " if passed else "FAIL  ") + msg)
    failed = sum(1 for p, _ in res if not p)
    print(f"\n{len(res) - failed}/{len(res)} checks passed. Static only: this is not docker compose config, an image build, or nginx -t.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
