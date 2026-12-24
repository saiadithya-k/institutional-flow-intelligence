"""Asynchronous REST client for Alpaca Market Data API v2 (Basic IEX plan)."""

import asyncio
from collections import deque
import time
from typing import Any

import httpx

from app.agent_framework.config import BackoffConfig, CircuitBreakerConfig
from app.agent_framework.reliability import CircuitBreaker, ExponentialBackoffPolicy
from app.core.exceptions import IFIException
from app.market_data.providers.alpaca.schemas import AlpacaUsageState
from app.market_data.providers.alpaca.validators import assert_iex_feed


class AlpacaConfigurationError(IFIException):
    def __init__(self, message: str = "ALPACA_API_KEY and ALPACA_API_SECRET are not configured.") -> None:
        super().__init__(message=message, status_code=400, error_code="alpaca_not_configured")


class AlpacaApiError(IFIException):
    def __init__(
        self,
        message: str,
        status_code: int = 502,
        error_code: str = "alpaca_api_error",
        details: Any = None,
    ) -> None:
        super().__init__(message=message, status_code=status_code, error_code=error_code, details=details)


class AlpacaRateLimitError(AlpacaApiError):
    def __init__(self, message: str, retry_after_seconds: int | None = None) -> None:
        super().__init__(
            message=message,
            status_code=429,
            error_code="alpaca_rate_limited",
            details={"retry_after_seconds": retry_after_seconds},
        )
        self.retry_after_seconds = retry_after_seconds


class AlpacaRestClient:
    """Async REST client for https://data.alpaca.markets."""

    def __init__(
        self,
        *,
        api_key: str | None,
        api_secret: str | None,
        base_url: str = "https://data.alpaca.markets",
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        max_rpm: int = 200,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
        self._api_secret = api_secret.strip() if api_secret else None
        self.base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout_seconds,
            headers={"Accept": "application/json"},
        )
        self.backoff = ExponentialBackoffPolicy(
            BackoffConfig(initial_delay_seconds=1.0, max_delay_seconds=15.0, multiplier=2.0, max_retries=max_retries)
        )
        self.circuit_breaker = CircuitBreaker(
            "alpaca_data_rest",
            CircuitBreakerConfig(failure_threshold=5, recovery_timeout_seconds=30.0),
        )
        self.usage = AlpacaUsageState(max_requests_per_minute=max_rpm)
        self._minute_window: deque[float] = deque()

    @property
    def has_credentials(self) -> bool:
        return bool(self._api_key and self._api_secret)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _redact(self, text: str) -> str:
        out = text
        if self._api_key:
            out = out.replace(self._api_key, "***REDACTED***")
        if self._api_secret:
            out = out.replace(self._api_secret, "***REDACTED***")
        return out

    def _track_rpm(self) -> None:
        now = time.monotonic()
        while self._minute_window and now - self._minute_window[0] >= 60.0:
            self._minute_window.popleft()
        if len(self._minute_window) >= self.usage.max_requests_per_minute:
            raise AlpacaRateLimitError(
                f"Alpaca historical RPM limit ({self.usage.max_requests_per_minute}) reached.",
                retry_after_seconds=60,
            )
        self._minute_window.append(now)
        self.usage.requests_last_minute = len(self._minute_window)
        self.usage.total_requests += 1

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.has_credentials:
            raise AlpacaConfigurationError()
        if not self.circuit_breaker.allow_request():
            raise AlpacaApiError("Alpaca circuit breaker is open.", status_code=503)

        self._track_rpm()
        headers = {
            "APCA-API-KEY-ID": self._api_key or "",
            "APCA-API-SECRET-KEY": self._api_secret or "",
        }
        attempt = 0
        while True:
            attempt += 1
            try:
                response = await self._client.get(path, params=params, headers=headers)
                if response.status_code == 429:
                    self.usage.rate_limit_hits += 1
                    retry_raw = response.headers.get("Retry-After")
                    retry_after = int(retry_raw) if retry_raw and retry_raw.isdigit() else None
                    self.circuit_breaker.record_failure()
                    if not self.backoff.can_retry(attempt):
                        raise AlpacaRateLimitError(
                            "Alpaca HTTP 429 rate limit exceeded.",
                            retry_after_seconds=retry_after,
                        )
                    await asyncio.sleep(
                        min(float(retry_after or self.backoff.compute_delay(attempt)), 15.0)
                    )
                    continue

                if response.status_code >= 500:
                    self.circuit_breaker.record_failure()
                    if self.backoff.can_retry(attempt):
                        await asyncio.sleep(self.backoff.compute_delay(attempt))
                        continue
                    raise AlpacaApiError(f"Alpaca HTTP {response.status_code}.", status_code=502)

                if response.status_code in (401, 403):
                    raise AlpacaApiError(
                        f"Alpaca authentication/entitlement error HTTP {response.status_code}.",
                        status_code=response.status_code,
                        error_code="alpaca_entitlement_error",
                    )

                if response.status_code >= 400:
                    raise AlpacaApiError(
                        f"Alpaca client error HTTP {response.status_code}: {self._redact(response.text)}",
                        status_code=response.status_code,
                    )

                self.circuit_breaker.record_success()
                return response.json()
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                self.circuit_breaker.record_failure()
                if self.backoff.can_retry(attempt):
                    await asyncio.sleep(self.backoff.compute_delay(attempt))
                    continue
                raise AlpacaApiError(
                    f"Alpaca transport error: {self._redact(str(exc))}",
                    status_code=503,
                ) from exc

    async def get_bars(
        self,
        *,
        symbols: list[str],
        timeframe: str,
        start: str | None = None,
        end: str | None = None,
        feed: str = "iex",
        adjustment: str = "raw",
        limit: int = 1000,
        page_token: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "symbols": ",".join(s.strip().upper() for s in symbols),
            "timeframe": timeframe,
            "feed": assert_iex_feed(feed),
            "adjustment": adjustment,
            "limit": limit,
        }
        if start:
            params["start"] = start
        if end:
            params["end"] = end
        if page_token:
            params["page_token"] = page_token
        return await self._get("/v2/stocks/bars", params)

    async def get_latest_bars(self, *, symbols: list[str], feed: str = "iex") -> dict[str, Any]:
        return await self._get(
            "/v2/stocks/bars/latest",
            {"symbols": ",".join(s.strip().upper() for s in symbols), "feed": assert_iex_feed(feed)},
        )

    async def get_latest_trades(self, *, symbols: list[str], feed: str = "iex") -> dict[str, Any]:
        return await self._get(
            "/v2/stocks/trades/latest",
            {"symbols": ",".join(s.strip().upper() for s in symbols), "feed": assert_iex_feed(feed)},
        )

    async def get_latest_quotes(self, *, symbols: list[str], feed: str = "iex") -> dict[str, Any]:
        return await self._get(
            "/v2/stocks/quotes/latest",
            {"symbols": ",".join(s.strip().upper() for s in symbols), "feed": assert_iex_feed(feed)},
        )

    async def get_snapshots(self, *, symbols: list[str], feed: str = "iex") -> dict[str, Any]:
        return await self._get(
            "/v2/stocks/snapshots",
            {"symbols": ",".join(s.strip().upper() for s in symbols), "feed": assert_iex_feed(feed)},
        )
