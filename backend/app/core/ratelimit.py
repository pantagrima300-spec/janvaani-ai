"""In-memory failed-login throttling.

Design notes (read before relying on it):
- Failures are counted per (client IP, email) pair and per client IP. Keying the lockout on the pair means an
  attacker on another IP cannot lock a real user out of their own account; the per-IP cap slows password spraying.
- State lives in process memory: it resets on restart and is NOT shared between workers. With N workers an attacker
  gets up to N times the allowance. For multi-worker or multi-host deployments move this to a shared store (Redis).
- A distributed attack spread over many IPs against one account is not stopped by this; it needs MFA / monitoring.
- Behind a reverse proxy the client IP is only correct if uvicorn runs with --proxy-headers and a trusted
  --forwarded-allow-ips (see docs/DEPLOYMENT.md); otherwise every user shares the proxy's IP.
"""
import threading
import time
from collections import defaultdict, deque


class FailureLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str, window: float, now: float) -> deque[float]:
        q = self._hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if not q:
            self._hits.pop(key, None)
        return q

    def retry_after(self, key: str, limit: int, window: float) -> int:
        """Seconds until `key` may try again, or 0 if it is under the limit."""
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, window, now)
            if len(q) < limit:
                return 0
            return max(1, int(window - (now - q[0])) + 1)

    def fail(self, key: str, window: float) -> None:
        now = time.monotonic()
        with self._lock:
            self._prune(key, window, now)
            self._hits[key].append(now)
            if len(self._hits) > 50_000:  # bound memory under a flood of distinct keys
                for k in list(self._hits)[:10_000]:
                    self._hits.pop(k, None)

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


login_limiter = FailureLimiter()
