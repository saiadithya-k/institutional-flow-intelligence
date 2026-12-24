"""Asynchronous REST client for Twelve Data with credit-limit tracking and key redaction."""

import asyncio
from collections import deque
from datetime import datetime, timezone
import re
import time
from typing import Any

import httpx

from app.agent_framework.config import BackoffConfig, CircuitBreakerConfig
from app.agent_framework.reliability import CircuitBreaker, ExponentialBackoffPolicy
from app.core.exceptions import IFIException
from app.market_data.providers.twelve_data.constants import ENDPOINT_CREDIT_COSTS
from app.market_data.providers.twelve_data.schemas import TwelveDataUsageState

_KEY_RE = re.compile(r"(apikey=)[^&\s\"']+", re.IGNORECASE)


def redact_td_secret(text: str, secret: str | None = None) -> str:
    cleaned = _KEY_RE.sub(r"\1***REDACTED***", text)
    if secret:
        cleaned = cleaned.replace(secret, "***REDACTED***")
    return cleaned


class TwelveDataConfigurationError(IFIException):
    def __init__(self, message: str = "TWELVE_DATA_API_KEY is not configured.") -> None:
        super().__init__(message=message, status_code=400, error_code="twelve_data_not_configured")


class TwelveDataApiError(IFIException):
    def __init__(
        self,
        message: str,
        status_code: int = 502,
        error_code: str = "twelve_data_api_error",
        details: Any = None,
    ) -> None:
        super().__init__(message=message, status_code=status_code, error_code=error_code, details=details)


class TwelveDataRateLimitError(TwelveDataApiError):
    def __init__(self, message: str, retry_after_seconds: int | None = None) -> None:
        super().__init__(
            message=message,
            status_code=429,
            error_code="twelve_data_rate_limited",
            details={"retry_after_seconds": retry_after_seconds},
        )
        self.retry_after_seconds = retry_after_seconds


class TwelveDataEntitlementError(TwelveDataApiError):
    def __init__(self, message: str) -> None:
        super().__init__(message=message, status_code=403, error_code="twelve_data_entitlement_restricted")


class TwelveDataClient:
    """Async REST client for https://api.twelvedata.com."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = "https://api.twelvedata.com",
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        max_credits_per_minute: int = 8,
        max_daily_credits: int = 800,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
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
            "twelve_data_rest",
            CircuitBreakerConfig(failure_threshold=5, recovery_timeout_seconds=30.0),
        )
        self.usage = TwelveDataUsageState(
            daily_limit=max_daily_credits,
            per_minute_limit=max_credits_per_minute,
        )
        self._minute_window: deque[tuple[float, int]] = deque()

    @property
    def has_api_key(self) -> bool:
        return bool(self._api_key)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _consume_credits(self, cost: int) -> None:
        if cost <= 0:
            return
        now = time.monotonic()
        while self._minute_window and now - self._minute_window[0][0] >= 60.0:
            self._minute_window.popleft()
        minute_used = sum(c for _, c in self._minute_window)
        if minute_used + cost > self.usage.per_minute_limit:
            raise TwelveDataRateLimitError(
                f"Twelve Data per-minute credit limit ({self.usage.per_minute_limit}) reached.",
                retry_after_seconds=60,
            )
        if self.usage.credits_used_today + cost > self.usage.daily_limit:
            raise TwelveDataRateLimitError(
                f"Twelve Data daily credit limit ({self.usage.daily_limit}) reached.",
                retry_after_seconds=3600,
            )
        self._minute_window.append((now, cost))
        self.usage.credits_used_current_minute = minute_used + cost
        self.usage.credits_used_today += cost

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._api_key:
            raise TwelveDataConfigurationError("TWELVE_DATA_API_KEY is not configured.")
        if not self.circuit_breaker.allow_request():
            raise TwelveDataApiError("Twelve Data circuit breaker is open.", status_code=503)

        cost = ENDPOINT_CREDIT_COSTS.get(path, 1)
        self._consume_credits(cost)

        query = dict(params or {})
        query["apikey"] = self._api_key

        attempt = 0
        while True:
            attempt += 1
            try:
                response = await self._client.get(path, params=query)
                if response.status_code == 429:
                    self.circuit_breaker.record_failure()
                    if not self.backoff.can_retry(attempt):
                        raise TwelveDataRateLimitError("Twelve Data HTTP 429 rate limit exceeded.")
                    await asyncio.sleep(self.backoff.compute_delay(attempt))
                    continue

                if response.status_code >= 500:
                    self.circuit_breaker.record_failure()
                    if self.backoff.can_retry(attempt):
                        await asyncio.sleep(self.backoff.compute_delay(attempt))
                        continue
                    raise TwelveDataApiError(f"Twelve Data HTTP {response.status_code}.", status_code=502)

                data = response.json()
                if isinstance(data, dict) and data.get("status") == "error":
                    code = data.get("code")
                    msg = redact_td_secret(str(data.get("message", "Unknown Twelve Data error")), self._api_key)
                    if code in (401, 403) or "plan" in msg.lower() or "upgrade" in msg.lower():
                        raise TwelveDataEntitlementError(msg)
                    if code == 429:
                        raise TwelveDataRateLimitError(msg)
                    raise TwelveDataApiError(msg, status_code=400)

                if response.status_code >= 400:
                    raise TwelveDataApiError(
                        f"Twelve Data HTTP {response.status_code}",
                        status_code=response.status_code,
                    )

                self.circuit_breaker.record_success()
                return data
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                self.circuit_breaker.record_failure()
                if self.backoff.can_retry(attempt):
                    await asyncio.sleep(self.backoff.compute_delay(attempt))
                    continue
                raise TwelveDataApiError(
                    f"Twelve Data transport error: {redact_td_secret(str(exc), self._api_key)}",
                    status_code=503,
                ) from exc

    async def get_api_usage(self) -> dict[str, Any]:
        data = await self._get("/api_usage")
        if "current_usage" in data:
            self.usage.credits_used_today = int(data["current_usage"])
        if "plan_limit" in data:
            self.usage.daily_limit = int(data["plan_limit"])
        if "plan_category" in data:
            self.usage.plan_category = str(data["plan_category"])
        self.usage.last_api_usage_sync_at = datetime.now(timezone.utc)
        return data

    async def get_time_series(
        self,
        *,
        symbol: str,
        interval: str,
        exchange: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        outputsize: int = 100,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "symbol": symbol.strip().upper(),
            "interval": interval,
            "outputsize": outputsize,
        }
        if exchange:
            params["exchange"] = exchange.strip().upper()
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        return await self._get("/time_series", params)

    async def get_price(self, *, symbol: str, exchange: str | None = None) -> dict[str, Any]:
        params = {"symbol": symbol.strip().upper()}
        if exchange:
            params["exchange"] = exchange.strip().upper()
        return await self._get("/price", params)

    async def get_quote(self, *, symbol: str, exchange: str | None = None) -> dict[str, Any]:
        params = {"symbol": symbol.strip().upper()}
        if exchange:
            params["exchange"] = exchange.strip().upper()
        return await self._get("/quote", params)

    async def symbol_search(self, *, symbol: str, outputsize: int = 20) -> dict[str, Any]:
        return await self._get("/symbol_search", {"symbol": symbol.strip(), "outputsize": outputsize})

    async def get_stocks(self, *, exchange: str | None = None, country: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if exchange:
            params["exchange"] = exchange.strip().upper()
        if country:
            params["country"] = country.strip()
        return await self._get("/stocks", params)

    async def get_forex_pairs(self) -> dict[str, Any]:
        return await self._get("/forex_pairs")

    async def get_exchanges(self) -> dict[str, Any]:
        return await self._get("/exchange")
