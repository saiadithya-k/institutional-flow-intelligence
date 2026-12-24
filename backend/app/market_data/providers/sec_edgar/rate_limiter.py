"""Shared application-wide SEC fair-access rate limiter and conditional HTTP cache."""

import asyncio
from dataclasses import dataclass
import time
from typing import Any


@dataclass
class CachedHttpEntry:
    """Stores conditional response headers and parsed payload for 304 cache hits."""

    etag: str | None
    last_modified: str | None
    payload: Any


class SharedSecRateLimiter:
    """Enforces a shared requests-per-second ceiling across all concurrent callers."""

    def __init__(self, max_requests_per_second: float = 5.0) -> None:
        if max_requests_per_second <= 0 or max_requests_per_second > 10.0:
            raise ValueError("SEC fair-access limit requires 0 < rps <= 10.0.")
        self.max_requests_per_second = max_requests_per_second
        self._min_interval = 1.0 / max_requests_per_second
        self._lock = asyncio.Lock()
        self._last_request_at = 0.0
        self._cache: dict[str, CachedHttpEntry] = {}
        self.total_requests = 0
        self.cache_hits = 0

    async def acquire(self) -> None:
        """Wait until the next request slot is permitted under the shared rate limit."""
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_request_at
            if self._last_request_at > 0 and elapsed < self._min_interval:
                await asyncio.sleep(self._min_interval - elapsed)
            self._last_request_at = time.monotonic()
            self.total_requests += 1

    def get_cached(self, url: str) -> CachedHttpEntry | None:
        return self._cache.get(url)

    def put_cached(
        self,
        url: str,
        *,
        etag: str | None,
        last_modified: str | None,
        payload: Any,
    ) -> None:
        if etag or last_modified:
            if len(self._cache) >= 512:
                # Bound cache size by evicting oldest key
                oldest = next(iter(self._cache))
                self._cache.pop(oldest, None)
            self._cache[url] = CachedHttpEntry(
                etag=etag, last_modified=last_modified, payload=payload
            )

