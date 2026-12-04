import pytest

from app.core.config import Settings, normalize_db_url


@pytest.mark.parametrize("raw,expected", [
    ("postgres://u:p@h:5432/d", "postgresql+psycopg://u:p@h:5432/d"),
    ("postgresql://u:p@h:5432/d?sslmode=require", "postgresql+psycopg://u:p@h:5432/d?sslmode=require"),
    ("postgresql+psycopg://u:p@h/d", "postgresql+psycopg://u:p@h/d"),
    ("sqlite:///./x.db", "sqlite:///./x.db"),
    ("", ""),
])
def test_normalize_db_url(raw, expected):
    assert normalize_db_url(raw) == expected


def test_settings_apply_normalisation_to_both_urls():
    s = Settings(database_url="postgres://app:p@h/d", migration_database_url="postgresql://own:p@h/d", secret_key="k" * 40)
    assert s.database_url.startswith("postgresql+psycopg://app:")
    assert s.migration_database_url.startswith("postgresql+psycopg://own:")


def test_installed_driver_is_psycopg3_and_engine_builds_without_connecting():
    import psycopg
    from sqlalchemy import create_engine

    assert int(psycopg.__version__.split(".")[0]) >= 3
    eng = create_engine(normalize_db_url("postgresql://u:p@127.0.0.1:1/d"))  # lazy: no connection made
    assert eng.dialect.driver == "psycopg"
