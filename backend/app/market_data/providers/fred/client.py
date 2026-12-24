"""Asynchronous HTTP client for FRED API v1 with strict secret redaction."""

import asyncio
import logging
import re
from typing import Any

import httpx

from app.agent_framework.config import BackoffConfig, CircuitBreakerConfig
from app.agent_framework.reliability import CircuitBreaker, ExponentialBackoffPolicy
from app.core.exceptions import IFIException

logger = logging.getLogger(__name__)

_API_KEY_RE = re.compile(r"(api_key=)[^&\s\"']+", re.IGNORECASE)


def redact_secret(text: str, secret: str | None = None) -> str:
    """Remove any FRED API key from error strings or URLs."""
    cleaned = _API_KEY_RE.sub(r"\1***REDACTED***", text)
    if secret:
        cleaned = cleaned.replace(secret, "***REDACTED***")
    return cleaned


class FredConfigurationError(IFIException):
    """Raised when FRED is enabled or called without a configured API key."""

    def __init__(self, message: str = "FRED_API_KEY is not configured.") -> None:
        super().__init__(
            message=message,
            status_code=400,
            error_code="fred_not_configured",
        )


class FredApiError(IFIException):
    """Raised on FRED REST API transport or non-2xx errors (never includes API key)."""

    def __init__(
        self,
        message: str,
        status_code: int = 502,
        error_code: str = "fred_api_error",
        details: Any = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            error_code=error_code,
            details=details,
        )


class FredRateLimitError(FredApiError):
    """Raised when FRED returns HTTP 429."""

    def __init__(self, message: str, retry_after_seconds: int | None = None) -> None:
        super().__init__(
            message=message,
            status_code=429,
            error_code="fred_rate_limited",
            details={"retry_after_seconds": retry_after_seconds},
        )
        self.retry_after_seconds = retry_after_seconds


class FredClient:
    """Async REST client for https://api.stlouisfed.org/fred."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = "https://api.stlouisfed.org/fred",
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
        self.base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout_seconds,
            headers={"Accept": "application/json", "User-Agent": "IFI-FRED-Client/1.0"},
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
            "fred_v1_rest",
            CircuitBreakerConfig(failure_threshold=5, recovery_timeout_seconds=30.0),
        )

    @property
    def has_api_key(self) -> bool:
        return bool(self._api_key)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._api_key:
            raise FredConfigurationError("FRED_API_KEY is not configured.")
        if not self.circuit_breaker.allow_request():
            raise FredApiError(
                "FRED circuit breaker is open.",
                status_code=503,
                error_code="fred_circuit_open",
            )

        query = dict(params or {})
        query["api_key"] = self._api_key
        query["file_type"] = "json"

        attempt = 0
        while True:
            attempt += 1
            try:
                response = await self._client.get(path, params=query)
                if response.status_code == 429:
                    retry_raw = response.headers.get("Retry-After")
                    retry_after = (
                        int(retry_raw) if retry_raw and retry_raw.isdigit() else None
                    )
                    self.circuit_breaker.record_failure()
                    if not self.backoff.can_retry(attempt):
                        raise FredRateLimitError(
                            "FRED API rate limit exceeded (HTTP 429).",
                            retry_after_seconds=retry_after,
                        )
                    delay = float(
                        retry_after
                        if retry_after is not None
                        else self.backoff.compute_delay(attempt)
                    )
                    await asyncio.sleep(min(delay, 15.0))
                    continue

                if response.status_code >= 500:
                    self.circuit_breaker.record_failure()
                    if self.backoff.can_retry(attempt):
                        await asyncio.sleep(self.backoff.compute_delay(attempt))
                        continue
                    raise FredApiError(
                        f"FRED server error HTTP {response.status_code}.",
                        status_code=502,
                    )

                if response.status_code >= 400:
                    safe_text = redact_secret(response.text, self._api_key)
                    raise FredApiError(
                        f"FRED client error HTTP {response.status_code}: {safe_text}",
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
                safe_msg = redact_secret(str(exc), self._api_key)
                raise FredApiError(
                    f"FRED transport error: {safe_msg}",
                    status_code=503,
                    error_code="fred_transport_error",
                ) from exc

    async def get_series(self, series_id: str) -> dict[str, Any]:
        return await self._get("/series", {"series_id": series_id.strip().upper()})

    async def get_series_observations(
        self,
        *,
        series_id: str,
        observation_start: str | None = None,
        observation_end: str | None = None,
        realtime_start: str | None = None,
        realtime_end: str | None = None,
        units: str = "lin",
        frequency: str | None = None,
        aggregation_method: str | None = None,
        output_type: int = 1,
        limit: int = 10000,
        offset: int = 0,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "series_id": series_id.strip().upper(),
            "units": units,
            "output_type": output_type,
            "limit": limit,
            "offset": offset,
        }
        if observation_start:
            params["observation_start"] = observation_start
        if observation_end:
            params["observation_end"] = observation_end
        if realtime_start:
            params["realtime_start"] = realtime_start
        if realtime_end:
            params["realtime_end"] = realtime_end
        if frequency:
            params["frequency"] = frequency
        if aggregation_method:
            params["aggregation_method"] = aggregation_method
        return await self._get("/series/observations", params)

    async def search_series(
        self, *, search_text: str, limit: int = 25, offset: int = 0
    ) -> dict[str, Any]:
        return await self._get(
            "/series/search",
            {"search_text": search_text.strip(), "limit": limit, "offset": offset},
        )

    async def get_series_updates(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return await self._get("/series/updates", {"limit": limit, "offset": offset})

    async def get_series_vintagedates(
        self, *, series_id: str, limit: int = 100, offset: int = 0
    ) -> dict[str, Any]:
        return await self._get(
            "/series/vintagedates",
            {"series_id": series_id.strip().upper(), "limit": limit, "offset": offset},
        )

    async def get_releases(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return await self._get("/releases", {"limit": limit, "offset": offset})

    async def get_release_dates(
        self, *, release_id: int, limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        return await self._get(
            "/release/dates",
            {"release_id": release_id, "limit": limit, "offset": offset},
        )

    async def get_release_series(
        self, *, release_id: int, limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        return await self._get(
            "/release/series",
            {"release_id": release_id, "limit": limit, "offset": offset},
        )

    async def get_sources(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return await self._get("/sources", {"limit": limit, "offset": offset})

    async def get_source_releases(
        self, *, source_id: int, limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        return await self._get(
            "/source/releases",
            {"source_id": source_id, "limit": limit, "offset": offset},
        )

    async def get_tags(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return await self._get("/tags", {"limit": limit, "offset": offset})

