"""Rule-based anomaly alerts, computed on demand (not stored).

For each (district partition, topic) and each partition overall, the last `alert_window_hours` are compared with the
preceding `alert_baseline_days`:
  - "emerging":      >= min_posts recent posts with no baseline posts at all
  - "volume_spike":  recent count >= ratio x expected count from the baseline daily rate
  - "negativity":    recent negative share >= baseline share + delta (needs >= min_posts in both periods)
Thresholds are configurable and uncalibrated; they are simple statistics, not a trained anomaly detector.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.intel import Post, Topic
from app.models.user import User


def _t(p: Post) -> datetime:
    d = p.published_at or p.fetched_at
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def visible_filter(stmt, user: User, model=Post):
    """State-wide rows (district NULL) are visible to all; district rows only to that district + state-level users."""
    if user.district_id is not None:
        stmt = stmt.where((model.district_id.is_(None)) | (model.district_id == user.district_id))
    return stmt


def compute_alerts(db: Session, user: User, now: datetime | None = None) -> list[dict]:
    s = get_settings()
    now = now or datetime.now(timezone.utc)
    recent_from = now - timedelta(hours=s.alert_window_hours)
    base_from = recent_from - timedelta(days=s.alert_baseline_days)
    posts = [p for p in db.scalars(visible_filter(select(Post), user)).all() if _t(p) >= base_from and _t(p) <= now]
    topics = {t.id: t for t in db.scalars(select(Topic)).all()}

    groups: dict[tuple, list[Post]] = {}
    for p in posts:
        groups.setdefault((p.district_id, None), []).append(p)
        if p.topic_id:
            groups.setdefault((p.district_id, p.topic_id), []).append(p)

    alerts: list[dict] = []
    for (did, tid), ps in groups.items():
        recent = [p for p in ps if _t(p) >= recent_from]
        base = [p for p in ps if _t(p) < recent_from]
        if len(recent) < s.alert_min_posts:
            continue
        scope = {"district_id": did, "topic_id": tid, "topic_label": topics[tid].label if tid in topics else None}
        neg_recent = sum(p.sentiment == "negative" for p in recent) / len(recent)
        expected = len(base) / s.alert_baseline_days * (s.alert_window_hours / 24)
        if not base:
            alerts.append({**scope, "kind": "emerging", "recent_posts": len(recent), "baseline_posts": 0,
                           "recent_negative_share": round(neg_recent, 3)})
        elif len(recent) >= s.alert_volume_ratio * max(expected, 1.0):
            alerts.append({**scope, "kind": "volume_spike", "recent_posts": len(recent), "baseline_posts": len(base),
                           "expected_posts": round(expected, 2), "recent_negative_share": round(neg_recent, 3)})
        if len(base) >= s.alert_min_posts:
            neg_base = sum(p.sentiment == "negative" for p in base) / len(base)
            if neg_recent >= neg_base + s.alert_negative_delta:
                alerts.append({**scope, "kind": "negativity", "recent_posts": len(recent), "baseline_posts": len(base),
                               "recent_negative_share": round(neg_recent, 3), "baseline_negative_share": round(neg_base, 3)})
    return sorted(alerts, key=lambda a: -a["recent_posts"])
