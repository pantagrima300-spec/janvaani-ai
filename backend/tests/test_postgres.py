"""PostgreSQL-only checks. Skipped on SQLite; run with TEST_DATABASE_URL pointing at a disposable local *_test database."""
import threading

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import SessionLocal
from app.services import audit

pytestmark = pytest.mark.skipif(not SessionLocal.kw["bind"].dialect.name == "postgresql", reason="needs PostgreSQL")


def _seed():
    with SessionLocal() as db:
        audit.record(db, "pg.seed", entity_type="t", entity_id="1")
        db.commit()


@pytest.mark.parametrize("stmt", ["UPDATE audit_logs SET action='x'", "DELETE FROM audit_logs", "TRUNCATE audit_logs", "TRUNCATE audit_logs CASCADE"])
def test_audit_log_rejects_mutation_including_truncate(stmt):
    _seed()
    with SessionLocal() as db:
        with pytest.raises(DBAPIError, match="append-only|permission denied"):  # trigger (owner) or privilege (app role)
            db.execute(text(stmt))
            db.commit()
    with SessionLocal() as db:
        assert db.execute(text("SELECT count(*) FROM audit_logs")).scalar() > 0


def test_concurrent_audit_writes_serialise_without_forking_the_chain():
    errors, n_threads, per = [], 6, 10

    def work(t):
        for i in range(per):
            with SessionLocal() as db:
                try:
                    audit.record(db, "pg.conc", entity_type="t", entity_id=f"{t}-{i}")
                    db.commit()
                except Exception as e:  # noqa: BLE001
                    errors.append(repr(e))

    ts = [threading.Thread(target=work, args=(t,)) for t in range(n_threads)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errors == []
    with SessionLocal() as db:
        assert audit.verify_chain(db) == (True, None)
