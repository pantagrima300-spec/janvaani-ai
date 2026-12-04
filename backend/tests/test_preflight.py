import importlib.util
import secrets
from pathlib import Path

_p = Path(__file__).resolve().parents[2] / "scripts" / "preflight.py"
_spec = importlib.util.spec_from_file_location("preflight", _p)
pf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pf)


def good():
    return {"ENVIRONMENT": "production", "SECRET_KEY": secrets.token_urlsafe(48), "POSTGRES_PASSWORD": secrets.token_urlsafe(24), "APP_DB_PASSWORD": secrets.token_urlsafe(24),
            "AUDIT_HMAC_KEY": secrets.token_urlsafe(48), "PUBLIC_ORIGIN": "https://janvaani.gov.test-host.in"}


def fails(env):
    return {n for lv, n, _ in pf.check(env) if lv == "FAIL"}


def test_good_config_passes():
    assert fails(good()) == set()


def test_example_file_is_rejected():
    env = pf.parse_env(str(Path(__file__).resolve().parents[2] / ".env.production.example"))
    assert {"SECRET_KEY", "POSTGRES_PASSWORD", "APP_DB_PASSWORD", "AUDIT_HMAC_KEY", "PUBLIC_ORIGIN"} <= fails(env)


def test_each_unsafe_setting_is_flagged():
    for patch, name in [({"SECRET_KEY": "short"}, "SECRET_KEY"), ({"SECRET_KEY": "a" * 40}, "SECRET_KEY"),
                        ({"POSTGRES_PASSWORD": "p@ss/word" * 3}, "POSTGRES_PASSWORD"),
                        ({"DATABASE_URL": "sqlite:///x.db"}, "DATABASE_URL"),
                        ({"DATABASE_URL": "postgresql+psycopg://janvaani_owner:x@db:5432/janvaani"}, "DATABASE_URL"),
                        ({"AUDIT_HMAC_KEY": "short"}, "AUDIT_HMAC_KEY"), ({"AUDIT_HMAC_KEY": ""}, "AUDIT_HMAC_KEY"),
                        ({"APP_DB_PASSWORD": "short"}, "APP_DB_PASSWORD"), ({"APP_DB_PASSWORD": ""}, "APP_DB_PASSWORD"),
                        ({"PUBLIC_ORIGIN": "http://site.in"}, "PUBLIC_ORIGIN"), ({"PUBLIC_ORIGIN": "*"}, "PUBLIC_ORIGIN"),
                        ({"ENABLE_API_DOCS": "true"}, "ENABLE_API_DOCS"), ({"ALLOW_PRIVATE_FEED_URLS": "true"}, "ALLOW_PRIVATE_FEED_URLS"),
                        ({"FORWARDED_ALLOW_IPS": "*"}, "FORWARDED_ALLOW_IPS"), ({"ENVIRONMENT": "development"}, "ENVIRONMENT")]:
        assert name in fails({**good(), **patch}), patch


def test_output_never_contains_secret_values(capsys):
    env = good()
    env["SECRET_KEY"] = "short"
    for _, _, msg in pf.check(env):
        assert "short" not in msg.replace("shorter", "")


def test_app_and_owner_passwords_must_differ():
    env = good()
    env["APP_DB_PASSWORD"] = env["POSTGRES_PASSWORD"]
    assert "APP_DB_PASSWORD" in fails(env)


def test_restricted_role_url_is_accepted():
    env = {**good(), "DATABASE_URL": "postgresql+psycopg://janvaani_app:x@db:5432/janvaani"}
    assert fails(env) == set()


def test_audit_key_must_differ_from_secret_key():
    env = good()
    env["AUDIT_HMAC_KEY"] = env["SECRET_KEY"]
    assert "AUDIT_HMAC_KEY" in fails(env)


def test_random_secrets_containing_xxx_or_your_are_not_mistaken_for_placeholders():
    env = {**good(), "SECRET_KEY": "Ab3dE-f9xxxK2m7Qp5Rt8Vw1Yz4Bc6Dg0Hj-yoUr_9Lk", "POSTGRES_PASSWORD": "Zq8xXxW3eR5tY7uI9oP1aS2dF4g"}
    assert fails(env) == set()
    assert "SECRET_KEY" in fails({**good(), "SECRET_KEY": "your_secret_key_goes_here_in_production_1"})
    assert "POSTGRES_PASSWORD" in fails({**good(), "POSTGRES_PASSWORD": "xxxxxxxxxxxxxxxxxxxxxxxx"})
