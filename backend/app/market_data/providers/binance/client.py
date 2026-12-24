"""Asynchronous REST client for Binance Spot public market-data endpoints."""

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any

import httpx

from app.agent_framework.config import BackoffConfig, CircuitBreakerConfig
from app.agent_framework.reliability import CircuitBreaker, ExponentialBackoffPolicy
from app.core.exceptions import IFIException
from app.market_data.providers.binance.constants import (
    MAX_AGG_TRADES_PER_REQUEST,
    MAX_DEPTH_LIMIT,
    MAX_KLINES_PER_REQUEST,
    MAX_TRADES_PER_REQUEST,
)
from app.market_data.providers.binance.schemas import BinanceRateLimitState

logger = logging.getLogger(__name__)


class BinanceApiError(IFIException):
    """Raised on Binance REST API transport or non-2xx errors."""

    def __init__(
        self,
        message: str,
        status_code: int = 502,
        error_code: str = "binance_api_error",
        details: Any = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            error_code=error_code,
            details=details,
        )


class BinanceRateLimitError(BinanceApiError):
    """Raised when Binance returns HTTP 429 or 418 rate-limit responses."""

    def __init__(self, message: str, retry_after_seconds: int | None = None) -> None:
        super().__init__(
            message=message,
            status_code=429,
            error_code="binance_rate_limited",
            details={"retry_after_seconds": retry_after_seconds},
        )
        self.retry_after_seconds = retry_after_seconds


class BinanceRestClient:
    """Async public REST client for https://data-api.binance.vision."""

    def __init__(
        self,
        base_url: str = "https://data-api.binance.vision",
        timeout_seconds: float = 10.0,
        max_retries: int = 3,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout_seconds,
            headers={"Accept": "application/json"},
        )
        self.backoff = ExponentialBackoffPolicy(
            BackoffConfig(
                initial_delay_seconds=0.5,
                max_delay_seconds=15.0,
                multiplier=2.0,
                max_retries=max_retries,
            )
        )
        self.circuit_breaker = CircuitBreaker(
            "binance_spot_rest",
            CircuitBreakerConfig(failure_threshold=5, recovery_timeout_seconds=30.0),
        )
        self.rate_limit_state = BinanceRateLimitState()

    async def aclose(self) -> None:
        """Close the underlying HTTP client if owned by this instance."""
        if self._owns_client:
            await self._client.aclose()

    def _update_rate_limits(self, headers: httpx.Headers) -> None:
        weight = headers.get("x-mbx-used-weight-1m")
        if weight and weight.isdigit():
            self.rate_limit_state.used_weight_1m = int(weight)

    async def _request(
        self, path: str, params: dict[str, Any] | None = None
    ) -> Any:
        if not self.circuit_breaker.allow_request():
            raise BinanceApiError(
                "Binance REST circuit breaker is open.",
                status_code=503,
                error_code="binance_circuit_open",
            )

        attempt = 0
        while True:
            attempt += 1
            try:
                response = await self._client.get(path, params=params)
                self._update_rate_limits(response.headers)

                if response.status_code in (429, 418):
                    retry_after_raw = response.headers.get("Retry-After")
                    retry_after = (
                        int(retry_after_raw)
                        if retry_after_raw and retry_after_raw.isdigit()
                        else None
                    )
                    self.rate_limit_state.retry_after_seconds = retry_after
                    self.rate_limit_state.last_rate_limited_at = datetime.now(
                        timezone.utc
                    )
                    self.rate_limit_state.total_rate_limit_hits += 1
                    self.circuit_breaker.record_failure()

                    if (
                        response.status_code == 418
                        or not self.backoff.can_retry(attempt)
                    ):
                        raise BinanceRateLimitError(
                            f"Binance rate limit exceeded ({response.status_code}).",
                            retry_after_seconds=retry_after,
                        )
                    wait_seconds = float(
                        retry_after
                        if retry_after is not None
                        else self.backoff.compute_delay(attempt)
                    )
                    await asyncio.sleep(min(wait_seconds, 15.0))
                    continue

                if response.status_code >= 500:
                    self.circuit_breaker.record_failure()
                    if self.backoff.can_retry(attempt):
                        await asyncio.sleep(self.backoff.compute_delay(attempt))
                        continue
                    raise BinanceApiError(
                        f"Binance server error HTTP {response.status_code}.",
                        status_code=502,
                    )

                if response.status_code >= 400:
                    raise BinanceApiError(
                        f"Binance client error HTTP {response.status_code}: {response.text}",
                        status_code=response.status_code,
                        details={"path": path, "status_code": response.status_code},
                    )

                self.circuit_breaker.record_success()
                return response.json()

            except (httpx.TimeoutException, httpx.TransportError) as exc:
                self.circuit_breaker.record_failure()
                if self.backoff.can_retry(attempt):
                    await asyncio.sleep(self.backoff.compute_delay(attempt))
                    continue
                raise BinanceApiError(
                    f"Binance transport error: {exc}",
                    status_code=503,
                    error_code="binance_transport_error",
                ) from exc

    async def ping(self) -> dict[str, Any]:
        """GET /api/v3/ping"""
        return await self._request("/api/v3/ping")

    async def get_server_time(self) -> int:
        """GET /api/v3/time -> serverTime in milliseconds."""
        data = await self._request("/api/v3/time")
        return int(data["serverTime"])

    async def get_exchange_info(
        self, symbols: list[str] | None = None
    ) -> dict[str, Any]:
        """GET /api/v3/exchangeInfo"""
        params: dict[str, Any] = {}
        if symbols:
            import json

            params["symbols"] = json.dumps(
                [s.strip().upper() for s in symbols],
                separators=(",", ":"),
            )
        return await self._request("/api/v3/exchangeInfo", params=params or None)

    async def get_klines(
        self,
        *,
        symbol: str,
        interval: str,
        start_time_ms: int | None = None,
        end_time_ms: int | None = None,
        limit: int = MAX_KLINES_PER_REQUEST,
    ) -> list[list[Any]]:
        """GET /api/v3/klines"""
        params: dict[str, Any] = {
            "symbol": symbol.strip().upper(),
            "interval": interval,
            "limit": min(max(1, limit), MAX_KLINES_PER_REQUEST),
        }
        if start_time_ms is not None:
            params["startTime"] = start_time_ms
        if end_time_ms is not None:
            params["endTime"] = end_time_ms
        return await self._request("/api/v3/klines", params=params)

    async def get_trades(
        self, *, symbol: str, limit: int = 500
    ) -> list[dict[str, Any]]:
        """GET /api/v3/trades"""
        params = {
            "symbol": symbol.strip().upper(),
            "limit": min(max(1, limit), MAX_TRADES_PER_REQUEST),
        }
        return await self._request("/api/v3/trades", params=params)

    async def get_agg_trades(
        self,
        *,
        symbol: str,
        start_time_ms: int | None = None,
        end_time_ms: int | None = None,
        from_id: int | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """GET /api/v3/aggTrades"""
        params: dict[str, Any] = {
            "symbol": symbol.strip().upper(),
            "limit": min(max(1, limit), MAX_AGG_TRADES_PER_REQUEST),
        }
        if from_id is not None:
            params["fromId"] = from_id
        if start_time_ms is not None:
            params["startTime"] = start_time_ms
        if end_time_ms is not None:
            params["endTime"] = end_time_ms
        return await self._request("/api/v3/aggTrades", params=params)

    async def get_depth(
        self, *, symbol: str, limit: int = 100
    ) -> dict[str, Any]:
        """GET /api/v3/depth"""
        params = {
            "symbol": symbol.strip().upper(),
            "limit": min(max(1, limit), MAX_DEPTH_LIMIT),
        }
        return await self._request("/api/v3/depth", params=params)

    async def get_ticker_24hr(self, *, symbol: str) -> dict[str, Any]:
        """GET /api/v3/ticker/24hr"""
        return await self._request(
            "/api/v3/ticker/24hr", params={"symbol": symbol.strip().upper()}
        )

    async def get_book_ticker(self, *, symbol: str) -> dict[str, Any]:
        """GET /api/v3/ticker/bookTicker"""
        return await self._request(
            "/api/v3/ticker/bookTicker", params={"symbol": symbol.strip().upper()}
        )
