import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.embeddings import EmbedderUnavailable, get_embedder
from app.ingest.feeds import Entry, FeedError, parse_feed
from app.ingest.fetch import FetchError, UnsafeURL, fetch
from app.models.intel import Post, Source
from app.models.user import District
from app.nlp.geo import detect_district
from app.nlp.language import detect_language
from app.nlp.sentiment import MODEL_NAME, score_text

log = logging.getLogger(__name__)


@dataclass
class IngestResult:
    source_id: int
    fetched: int = 0
    new: int = 0
    error: str | None = None


def _uid(e: Entry) -> str:
    return hashlib.sha256(f"{e.guid or ''}|{e.url or ''}|{e.title}".encode()).hexdigest()


def ingest_source(db: Session, src: Source, fetcher: Callable[[str], bytes] = fetch) -> IngestResult:
    """Fetch one feed, analyse new entries, store them. Commits. Never raises for feed problems."""
    res = IngestResult(src.id)
    src.last_fetched_at = datetime.now(timezone.utc)
    try:
        entries = parse_feed(fetcher(src.url))
    except (UnsafeURL, FetchError, FeedError) as e:
        src.last_status, src.last_error, res.error = "error", str(e)[:500], str(e)[:500]
        db.commit()
        return res
    res.fetched = len(entries)

    seen = set(db.scalars(select(Post.uid).where(Post.source_id == src.id)).all())
    fresh: list[Entry] = []
    for e in entries:
        u = _uid(e)
        if u not in seen:
            seen.add(u)
            fresh.append(e)

    texts = [f"{e.title}. {e.text[:1000]}" for e in fresh]
    vecs, emb_name = None, None
    if texts:
        try:
            emb = get_embedder()
            vecs, emb_name = emb.embed(texts), emb.name
        except EmbedderUnavailable as ex:  # still store posts; they just can't be clustered until re-embedded
            log.warning("Embedding unavailable during ingest: %s", ex)

    dist_ids = {d.code: d.id for d in db.scalars(select(District)).all()}
    for i, e in enumerate(fresh):
        full = f"{e.title}. {e.text}"
        label, score = score_text(full)
        geo = detect_district(full)
        db.add(Post(
            mentioned_district_id=dist_ids.get(geo[0]) if geo else None, mention_term=geo[1] if geo else None,
            source_id=src.id, uid=_uid(e), title=e.title[:500], text=e.text[:10000], url=(e.url or None) and e.url[:1000],
            published_at=e.published, district_id=src.district_id, language=detect_language(full),
            sentiment=label, sentiment_score=score, sentiment_model=MODEL_NAME,
            embedding=vecs[i].astype("float32").tobytes() if vecs is not None else None, embedding_model=emb_name,
        ))
    res.new = len(fresh)
    src.last_status, src.last_error = "ok", None
    db.commit()
    return res
