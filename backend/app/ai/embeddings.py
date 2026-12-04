import hashlib
import logging
import re
from typing import Protocol

import httpx
import numpy as np

from app.core.config import get_settings

log = logging.getLogger(__name__)


class EmbedderUnavailable(RuntimeError):
    pass


class Embedder(Protocol):
    name: str
    default_min_score: float

    def embed(self, texts: list[str]) -> np.ndarray: ...


_SPLIT = re.compile(r"[\s\.,;:!?\"'()\[\]{}<>|/\\।॥\-–—]+")


class HashingEmbedder:
    """Deterministic lexical embedder (hashed unigrams + char trigrams). DEV/TEST FALLBACK ONLY:
    it matches shared words, not meaning, and has no cross-lingual ability."""

    name = "hashing-v1"
    default_min_score = 0.12  # uncalibrated
    DIM = 2048

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.DIM, dtype=np.float32)
        for w in filter(None, _SPLIT.split(text.lower())):
            for feat, wt in [(w, 1.0)] + [(g, 0.5) for g in (f"#{w}#"[i:i + 3] for i in range(max(1, len(w))))]:
                h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "big")
                v[h % self.DIM] += wt
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._vec(t) for t in texts]) if texts else np.zeros((0, self.DIM), np.float32)


class OllamaEmbedder:
    # Calibrated on a SMALL sample (4 synthetic docs, 11 queries, BGE-M3): relevant/paraphrase/Hindi-cross-lingual
    # queries scored 0.615-0.78; unrelated 0.23-0.32; on-topic-but-absent 0.41-0.45. 0.55 sits in the gap.
    # Re-check on real IPRD documents before relying on it.
    default_min_score = 0.55

    def __init__(self, url: str, model: str):
        self.url, self.model, self.name = url.rstrip("/"), model, f"ollama:{model}"

    def embed(self, texts: list[str]) -> np.ndarray:
        try:
            r = httpx.post(f"{self.url}/api/embed", json={"model": self.model, "input": texts}, timeout=120)
            r.raise_for_status()
            arr = np.array(r.json()["embeddings"], dtype=np.float32)
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise EmbedderUnavailable(f"Ollama embedding failed ({self.model}): {e}") from e
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        return arr / np.where(norms == 0, 1, norms)


_cached: Embedder | None = None


def _ollama_has(url: str, model: str) -> bool:
    try:
        tags = httpx.get(f"{url.rstrip('/')}/api/tags", timeout=3).json().get("models", [])
    except (httpx.HTTPError, ValueError):
        return False
    return any(m.get("name", "").split(":")[0] == model.split(":")[0] for m in tags)


def get_embedder() -> Embedder:
    """auto = BGE-M3 via Ollama if pulled, else the lexical fallback (with a loud warning)."""
    global _cached
    if _cached is not None:
        return _cached
    s = get_settings()
    if s.embedding_backend == "hashing":
        _cached = HashingEmbedder()
    elif s.embedding_backend == "ollama":
        _cached = OllamaEmbedder(s.ollama_url, s.ollama_embed_model)  # fails per-call if unavailable
    elif _ollama_has(s.ollama_url, s.ollama_embed_model):
        _cached = OllamaEmbedder(s.ollama_url, s.ollama_embed_model)
    else:
        log.warning("Embedding model '%s' not available in Ollama; using lexical HASHING fallback "
                    "(not semantic). Run `ollama pull %s` and restart.", s.ollama_embed_model, s.ollama_embed_model)
        _cached = HashingEmbedder()
    return _cached


def reset_embedder() -> None:
    global _cached
    _cached = None
