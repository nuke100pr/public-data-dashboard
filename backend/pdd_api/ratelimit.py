"""Rate limiting (ADR-011): in-process sliding window, policies from api_limit_policies.

One API process per deployment (scale up, not out) keeps this exact and dependency-free. If the API is ever
run as several replicas, swap `SlidingWindowLimiter` for a shared store (PostgreSQL or Redis) behind the
same interface.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque

from sqlalchemy import text

from .db import get_engine


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float = 60.0) -> tuple[bool, int, float]:
        """Returns (allowed, remaining, retry_after_seconds)."""
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return False, 0, max(0.0, q[0] + window - now)
            q.append(now)
            if len(self._hits) > 100_000:      # bound memory under key-spraying
                self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > now - window}
            return True, limit - len(q), 0.0


class Policies:
    """Cached for 60 s so admins can change limits without a restart."""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[int, int | None]] = {}
        self._loaded = 0.0

    def get(self, name: str) -> tuple[int, int | None]:
        if time.monotonic() - self._loaded > 60:
            try:
                with get_engine().connect() as c:
                    rows = c.execute(text("SELECT name, requests_per_minute, max_export_rows FROM api_limit_policies"))
                    self._cache = {r.name: (r.requests_per_minute, r.max_export_rows) for r in rows}
                self._loaded = time.monotonic()
            except Exception as exc:  # limits must not take the API down; keep last known values
                logging.getLogger(__name__).warning("could not load API limit policies: %s", exc)
        return self._cache.get(name, {"anonymous": (60, 100_000), "registered": (300, 1_000_000),
                                      "admin": (1000, None)}.get(name, (60, 100_000)))


limiter = SlidingWindowLimiter()
policies = Policies()
