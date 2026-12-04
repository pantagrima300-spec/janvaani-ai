"""The static deployment checker must pass on the real files and fail when a security property is broken."""
import importlib.util
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("check_deploy", ROOT / "scripts" / "check_deploy.py")
cd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cd)


def _copy(tmp_path):
    for rel in ("docker-compose.yml", ".env.production.example", "deploy/nginx.conf", "backend/Dockerfile", "backend/.dockerignore",
                "backend/requirements.txt", "frontend/Dockerfile", "frontend/.dockerignore"):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, dst)
    return tmp_path


def _failed(root):
    return [m for p, m in cd.check(root) if not p]


def _edit(root, rel, old, new):
    f = root / rel
    t = f.read_text(encoding="utf-8")
    assert old in t, f"{old!r} not in {rel}"
    f.write_text(t.replace(old, new, 1), encoding="utf-8")


def test_real_files_pass():
    assert _failed(ROOT) == []


def test_publishing_the_database_port_is_caught(tmp_path):
    r = _copy(tmp_path)
    _edit(r, "docker-compose.yml", "    networks: [data]            # internal", '    ports: ["5432:5432"]\n    networks: [data]            # internal')
    assert any("only 'proxy' publishes ports" in m for m in _failed(r))


def test_giving_the_backend_the_owner_role_is_caught(tmp_path):
    r = _copy(tmp_path)
    _edit(r, "docker-compose.yml", "postgresql+psycopg://janvaani_app:${APP_DB_PASSWORD", "postgresql+psycopg://janvaani_owner:${POSTGRES_PASSWORD")
    assert any("restricted role" in m for m in _failed(r))


def test_audit_key_in_migrate_container_is_caught(tmp_path):
    r = _copy(tmp_path)
    _edit(r, "docker-compose.yml", "      ENVIRONMENT: migration", "      ENVIRONMENT: production\n      AUDIT_HMAC_KEY: ${AUDIT_HMAC_KEY}")
    assert any("migrate" in m for m in _failed(r))


def test_wildcard_forwarded_ips_and_literal_secret_are_caught(tmp_path):
    r = _copy(tmp_path)
    _edit(r, "docker-compose.yml", "FORWARDED_ALLOW_IPS: 172.28.0.10", "FORWARDED_ALLOW_IPS: '*'")
    _edit(r, "docker-compose.yml", "POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?", "POSTGRES_PASSWORD: hunter2hunter2 #${POSTGRES_PASSWORD:?")
    bad = _failed(r)
    assert any("FORWARDED_ALLOW_IPS" in m for m in bad) and any("literal secrets" in m for m in bad)


def test_real_looking_secret_in_env_example_is_caught(tmp_path):
    r = _copy(tmp_path)
    _edit(r, ".env.production.example", "SECRET_KEY=CHANGE_ME_generate_on_the_server", "SECRET_KEY=Zk3f9Qw8Lm2Xp7Vb1Nc4Rt6Yh0Ud5Sa")
    assert any("placeholders" in m for m in _failed(r))


def test_nginx_regressions_are_caught(tmp_path):
    r = _copy(tmp_path)
    _edit(r, "deploy/nginx.conf", "proxy_pass http://backend:8000;", "proxy_pass http://backnd:8000;")
    _edit(r, "deploy/nginx.conf", "ssl_protocols TLSv1.2 TLSv1.3;", "ssl_protocols TLSv1 TLSv1.1 TLSv1.2;")
    _edit(r, "deploy/nginx.conf", "client_max_body_size 12m;", "client_max_body_size 12m")
    bad = _failed(r)
    assert any("upstream" in m for m in bad) and any("TLS 1.2" in m for m in bad) and any("end with ';'" in m for m in bad)


def test_root_user_in_dockerfile_is_caught(tmp_path):
    r = _copy(tmp_path)
    _edit(r, "backend/Dockerfile", "USER app", "USER root")
    assert any("non-root" in m for m in _failed(r))
