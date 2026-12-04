"""Explainable priority score for an issue (0-100).

This is a TRANSPARENT HEURISTIC for ordering a human work queue, not a prediction of impact. Every component is
returned with its raw inputs, its 0-1 value, its weight and its contribution so a reviewer can see exactly why an
issue ranks where it does. The caps and weights below are uncalibrated judgement calls, not fitted to outcomes; tune
them with reviewers on real cases before leaning on the ordering.

Components (recent window = last WINDOW_HOURS; baseline = the preceding BASELINE_DAYS):
  volume     recent post count, saturating at VOLUME_CAP
  growth     recent count vs. what the baseline rate would predict, saturating at GROWTH_CAP times
  negativity share of recent posts the keyword lexicon marks negative (the lexicon is unvalidated)
  sources    number of distinct feeds reporting recently, saturating at SOURCES_CAP (cross-source corroboration)
  spread     number of distinct districts named/attributed across the issue's posts, saturating at SPREAD_CAP
"""
from datetime import datetime, timedelta, timezone

from app.models.intel import Post

WINDOW_HOURS = 72
BASELINE_DAYS = 7
VOLUME_CAP = 20
GROWTH_CAP = 4.0
SOURCES_CAP = 4
SPREAD_CAP = 3
WEIGHTS = {"volume": 0.30, "growth": 0.25, "negativity": 0.20, "sources": 0.15, "spread": 0.10}
BANDS = ((60, "high"), (35, "medium"), (0, "low"))
CAVEAT = ("Heuristic for ordering a review queue. Weights and caps are uncalibrated, sentiment is a keyword lexicon, "
          "and the score does not predict impact.")


def _t(p: Post) -> datetime:
    d = p.published_at or p.fetched_at
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _attr_district(p: Post) -> int | None:
    return p.district_id if p.district_id is not None else p.mentioned_district_id


def compute_priority(posts: list[Post], now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    recent_from = now - timedelta(hours=WINDOW_HOURS)
    base_from = recent_from - timedelta(days=BASELINE_DAYS)
    recent = [p for p in posts if recent_from <= _t(p) <= now]
    base = [p for p in posts if base_from <= _t(p) < recent_from]

    expected = len(base) / BASELINE_DAYS * (WINDOW_HOURS / 24)
    ratio = len(recent) / max(expected, 1.0)
    neg = (sum(p.sentiment == "negative" for p in recent) / len(recent)) if recent else 0.0
    n_sources = len({p.source_id for p in recent})
    n_districts = len({d for d in (_attr_district(p) for p in posts) if d is not None})

    raw = {
        "volume": (len(recent), f"{len(recent)} posts in the last {WINDOW_HOURS} h (full score at {VOLUME_CAP})",
                   min(1.0, len(recent) / VOLUME_CAP)),
        "growth": (round(ratio, 2), f"{len(recent)} recent vs {expected:.1f} expected from the prior {BASELINE_DAYS} days "
                                    f"(full score at {GROWTH_CAP:g}x)",
                   max(0.0, min(1.0, (ratio - 1) / (GROWTH_CAP - 1))) if recent else 0.0),
        "negativity": (round(neg, 3), f"{round(neg * 100)}% of recent posts read as negative (lexicon, unvalidated)", neg),
        "sources": (n_sources, f"{n_sources} distinct feed(s) reporting recently (full score at {SOURCES_CAP})",
                    min(1.0, n_sources / SOURCES_CAP)),
        "spread": (n_districts, f"{n_districts} district(s) named or attributed (full score at {SPREAD_CAP})",
                   min(1.0, n_districts / SPREAD_CAP)),
    }
    components, total = [], 0.0
    for key, w in WEIGHTS.items():
        value, text, norm = raw[key]
        c = round(100 * w * norm, 1)
        total += c
        components.append({"key": key, "raw": value, "detail": text, "value": round(norm, 3), "weight": w, "contribution": c})
    score = round(total)
    band = next(name for floor, name in BANDS if score >= floor)
    return {"score": score, "band": band, "components": components, "window_hours": WINDOW_HOURS,
            "recent_posts": len(recent), "total_posts": len(posts), "caveat": CAVEAT}
