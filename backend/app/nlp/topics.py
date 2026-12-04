"""BERTopic-style topic discovery: embeddings -> DBSCAN (cosine) -> class-based TF-IDF keyword labels.

This follows the architecture PDF's "BERTopic + DBSCAN" idea but is NOT BERTopic (which needs torch/UMAP/HDBSCAN):
it reuses the project's embedder and scikit-learn's DBSCAN, then labels clusters with the c-TF-IDF formula BERTopic
uses. Clustering is done per district partition so topics never mix (or leak) text across districts.
The eps defaults are uncalibrated starting points; tune on real posts.
"""
import math
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

import numpy as np
from sklearn.cluster import DBSCAN
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.ai.embeddings import get_embedder
from app.core.config import get_settings
from app.models.intel import Post, Topic

_TOKEN = re.compile(r"[\s\.,;:!?\"'()\[\]{}<>|/\\।॥\-–—]+")
STOP = set("""
the a an and or of to in on at for from by with is are was were be been has have had it its this that these those as
but not no will would can could may also after before over under into than then there their they them he she we you i
said says say new news more most one two about up out all any who which what when where how
और का की के को में से पर है हैं था थे थी यह वह इस उस ने एक भी तो कि जो या हो गया गई गए कर रहा रही रहे लिए साथ द्वारा
""".split())


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.split(text.lower()) if len(t) >= 3 and not t.isdigit() and t not in STOP]


def default_eps() -> float:
    s = get_settings()
    if s.cluster_eps is not None:
        return s.cluster_eps
    # Hashing fallback: swept on 68 live BBC posts: >=0.7 lumps everything by language, 0.6 stays conservative
    # (leaves ambiguous posts unclustered). It is a lexical embedder, so topic quality stays poor until BGE-M3 is used.
    # The BGE-M3 value (0.4) is an UNTESTED guess: sweep it on real data once the model is installed.
    return 0.6 if get_embedder().name.startswith("hashing") else 0.4


def label_clusters(texts_by_cluster: dict[int, list[str]], top_n: int = 5) -> dict[int, list[str]]:
    """c-TF-IDF (Grootendorst 2022): tf(term, class) * log(1 + A / freq(term across all classes))."""
    counts = {c: Counter(tok for t in texts for tok in _tokens(t)) for c, texts in texts_by_cluster.items()}
    total = Counter()
    for cnt in counts.values():
        total.update(cnt)
    avg_words = sum(sum(c.values()) for c in counts.values()) / max(1, len(counts))
    out: dict[int, list[str]] = {}
    for c, cnt in counts.items():
        n = sum(cnt.values()) or 1
        scored = {t: (f / n) * math.log(1 + avg_words / total[t]) for t, f in cnt.items()}
        out[c] = [t for t, _ in sorted(scored.items(), key=lambda kv: (-kv[1], kv[0]))[:top_n]]
    return out


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def rebuild_topics(db: Session, now: datetime | None = None) -> dict:
    """Re-cluster recent posts for every district partition. Caller commits."""
    s = get_settings()
    emb_name = get_embedder().name
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=s.cluster_window_days)
    eps = default_eps()
    posts = db.scalars(select(Post).where(Post.embedding_model == emb_name)).all()
    posts = [p for p in posts if _utc(p.published_at or p.fetched_at) >= since]
    parts: dict[int | None, list[Post]] = {}
    for p in posts:
        parts.setdefault(p.district_id, []).append(p)

    # Reset previous topics for every partition that has posts or existing topics, then rebuild.
    existing = set(db.scalars(select(Topic.district_id).distinct()).all())
    for did in set(parts) | existing:
        ids = db.scalars(select(Topic.id).where(Topic.district_id.is_(None) if did is None else Topic.district_id == did)).all()
        if ids:
            db.execute(update(Post).where(Post.topic_id.in_(ids)).values(topic_id=None))
            db.query(Topic).filter(Topic.id.in_(ids)).delete(synchronize_session=False)

    created = clustered = 0
    for did, group in parts.items():
        if len(group) < s.cluster_min_samples:
            continue
        X = np.stack([np.frombuffer(p.embedding, dtype=np.float32) for p in group])
        labels = DBSCAN(eps=eps, min_samples=s.cluster_min_samples, metric="cosine").fit(X).labels_
        by: dict[int, list[Post]] = {}
        for p, lab in zip(group, labels):
            if lab >= 0:
                by[int(lab)] = by.get(int(lab), []) + [p]
        kws = label_clusters({c: [f"{p.title}. {p.text[:500]}" for p in ps] for c, ps in by.items()})
        for c, ps in by.items():
            t = Topic(district_id=did, label=", ".join(kws[c][:3]) or f"cluster {c}", keywords=kws[c], size=len(ps))
            db.add(t)
            db.flush()
            for p in ps:
                p.topic_id = t.id
            created += 1
            clustered += len(ps)
    return {"posts_considered": len(posts), "topics": created, "posts_clustered": clustered,
            "eps": eps, "embedder": emb_name}


def topic_counts(db: Session) -> int:
    return db.scalar(select(func.count(Topic.id))) or 0
