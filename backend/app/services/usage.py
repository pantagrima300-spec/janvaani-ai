"""Usage metering: counts, errors and latency of metered operations. It never breaks the request it measures.

Not recorded: prompts, generated text, document content, or any money figure. The platform has no billing and no price
data, so there is no cost estimate; `units` is only a raw size (output characters, new posts).
"""
import logging
import time
from contextlib import contextmanager

from sqlalchemy.orm import Session

from app.models.appsetting import UsageEvent

log = logging.getLogger(__name__)


def record(db: Session, kind: str, user_id: int | None, ok: bool, latency_ms: int,
           provider: str | None = None, units: int | None = None) -> None:
    """Add an event and commit. Call only where nothing else is pending on `db`. Swallows its own failures."""
    try:
        db.add(UsageEvent(kind=kind, user_id=user_id, ok=ok, latency_ms=max(0, latency_ms), provider=provider, units=units))
        db.commit()
    except Exception:  # noqa: BLE001 - metering must never fail a user's request
        db.rollback()
        log.exception("usage metering failed")


@contextmanager
def track(db: Session, kind: str, user_id: int | None, provider: str | None = None):
    """Time a block; records ok=False if it raises. The yielded dict lets the block set `units` / `provider`."""
    info: dict = {"units": None, "provider": provider}
    start = time.perf_counter()
    try:
        yield info
    except BaseException:
        record(db, kind, user_id, False, int((time.perf_counter() - start) * 1000), info["provider"], info["units"])
        raise
    record(db, kind, user_id, True, int((time.perf_counter() - start) * 1000), info["provider"], info["units"])
