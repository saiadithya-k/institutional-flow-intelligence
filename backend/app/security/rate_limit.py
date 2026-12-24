"""In-memory sliding-window rate limiter for auth-sensitive endpoints."""

from collections import deque
import time

from app.core.exceptions import IFIException


class AuthRateLimiter:
    """Bounded sliding-window rate limiter keyed by client/endpoint."""

    def __init__(self, *, max_attempts: int = 20, window_seconds: int = 60) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = {}

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        q = self._buckets.setdefault(key, deque())
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= self.max_attempts:
            raise IFIException(
                status_code=429,
                error_code="RATE_LIMIT_EXCEEDED",
                message="Too many authentication requests; please retry shortly.",
            )
        q.append(now)
