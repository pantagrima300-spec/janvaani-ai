import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.audit import AuditLog

GENESIS = "0" * 64
_LOCK_KEY = 7_460_117_001  # arbitrary app-wide advisory-lock id for the audit chain
_MAC_TAG = b"janvaani-audit-mac-v1:"
ANCHOR_RE = re.compile(r"^(\d{1,12}):([0-9a-f]{64})$")


def _digest(prev_hash, ts: datetime, user_id, action, entity_type, entity_id, ip, details) -> str:
    payload = json.dumps(
        [prev_hash, ts.astimezone(timezone.utc).isoformat(), user_id, action, entity_type, entity_id, ip, details],
        sort_keys=True,
        default=str,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _keys() -> tuple[str, list[str]]:
    """(current key, previous keys). Read per call so tests and rotation need no restart logic."""
    s = get_settings()
    return s.audit_hmac_key, [k.strip() for k in s.audit_hmac_keys_previous.split(",") if k.strip()]


def _mac(key: str, row_hash: str) -> str:
    # The hash already commits to the entry's content and to prev_hash, so a MAC over it binds content and position.
    return hmac.new(key.encode(), _MAC_TAG + row_hash.encode(), hashlib.sha256).hexdigest()


def record(
    db: Session,
    action: str,
    user_id: int | None = None,
    entity_type: str | None = None,
    entity_id: str | int | None = None,
    ip: str | None = None,
    details: dict | None = None,
) -> AuditLog:
    """Append an entry to the hash chain. Caller commits, so it is atomic with the action.

    Concurrency: on Postgres a transaction-scoped advisory lock serialises writers until the caller commits.
    SQLite has a single writer, and a unique index on prev_hash (migration 0005) turns any remaining fork
    into an IntegrityError instead of a silently broken chain.
    With AUDIT_HMAC_KEY set, each entry also carries a keyed MAC that only the backend can produce.
    """
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    last = db.scalar(select(AuditLog).order_by(AuditLog.id.desc()).limit(1))
    prev = last.hash if last else GENESIS
    ts = datetime.now(timezone.utc)
    eid = str(entity_id) if entity_id is not None else None
    h = _digest(prev, ts, user_id, action, entity_type, eid, ip, details)
    key, _ = _keys()
    row = AuditLog(
        ts=ts, user_id=user_id, action=action, entity_type=entity_type, entity_id=eid,
        ip_address=ip, details=details, prev_hash=prev, hash=h, mac=_mac(key, h) if key else None,
    )
    db.add(row)
    db.flush()
    return row


@dataclass
class ChainResult:
    ok: bool
    first_bad_id: int | None = None
    reason: str | None = None
    entries: int = 0
    keyed_entries: int = 0
    legacy_entries: int = 0  # entries written before the MAC key existed: hash-chained but NOT keyed
    head_id: int | None = None
    head_hash: str | None = None
    anchor_status: str | None = None  # None (no anchor given) | ok | missing | mismatch


def verify_detail(db: Session, anchor: tuple[int, str] | None = None) -> ChainResult:
    """Recompute every hash and every MAC. Optionally check an externally recorded anchor (id, hash).

    Detects: a changed row, a deleted or reordered row, a forged entry with a wrong hash, a forged entry with a correct hash but
    no valid MAC, and (only when an anchor is supplied) deleted newest entries. Does NOT detect: anything inside the legacy
    unkeyed segment that an attacker re-hashes consistently; deletion of newest entries newer than your last recorded anchor.
    """
    key, previous = _keys()
    keys = ([key] if key else []) + previous
    prev = GENESIS
    seen_keyed = False
    n = keyed = legacy = 0
    head_id = head_hash = None
    anchor_hash = None

    def bad(r: AuditLog, why: str) -> ChainResult:
        return ChainResult(False, r.id, why, n, keyed, legacy, head_id, head_hash)

    for r in db.scalars(select(AuditLog).order_by(AuditLog.id)):
        ts = r.ts if r.ts.tzinfo else r.ts.replace(tzinfo=timezone.utc)
        expected = _digest(prev, ts, r.user_id, r.action, r.entity_type, r.entity_id, r.ip_address, r.details)
        if r.prev_hash != prev:
            return bad(r, "entry does not link to the previous entry (a row was removed, inserted or reordered)")
        if r.hash != expected:
            return bad(r, "entry content does not match its hash (the row was altered)")
        if r.mac is None:
            if seen_keyed:
                return bad(r, "unkeyed entry after keyed entries (forged or written without the key)")
            legacy += 1
        else:
            if not keys:
                return bad(r, "keyed entries exist but AUDIT_HMAC_KEY is not configured here, so they cannot be verified")
            if not any(hmac.compare_digest(r.mac, _mac(k, r.hash)) for k in keys):
                return bad(r, "MAC does not verify (forged entry, or the key was changed without AUDIT_HMAC_KEYS_PREVIOUS)")
            seen_keyed = True
            keyed += 1
        n += 1
        prev = r.hash
        head_id, head_hash = r.id, r.hash
        if anchor and r.id == anchor[0]:
            anchor_hash = r.hash

    res = ChainResult(True, None, None, n, keyed, legacy, head_id, head_hash)
    if anchor:
        if anchor_hash is None:
            res.ok, res.anchor_status = False, "missing"
            res.reason = "the anchored entry no longer exists: the newest entries were removed (or the anchor is wrong)"
        elif anchor_hash != anchor[1]:
            res.ok, res.anchor_status = False, "mismatch"
            res.reason = "the entry at the anchored position has a different hash than the recorded anchor"
        else:
            res.anchor_status = "ok"
    return res


def verify_chain(db: Session) -> tuple[bool, int | None]:
    """Backwards-compatible wrapper: (ok, first_bad_id)."""
    r = verify_detail(db)
    return r.ok, r.first_bad_id


def current_anchor(db: Session) -> tuple[int, str, int] | None:
    """(id, hash, entries) of the newest entry, or None when the log is empty. Record it OUTSIDE the database."""
    last = db.scalar(select(AuditLog).order_by(AuditLog.id.desc()).limit(1))
    if not last:
        return None
    return last.id, last.hash, db.scalar(select(func.count(AuditLog.id))) or 0


def parse_anchor(s: str) -> tuple[int, str]:
    m = ANCHOR_RE.match(s.strip())
    if not m:
        raise ValueError("anchor must look like <id>:<64 hex characters>")
    return int(m.group(1)), m.group(2)
