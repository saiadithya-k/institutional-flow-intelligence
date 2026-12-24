"""Asynchronous HTTP client for Frankfurter v2 reference-rate API."""

import asyncio
import logging
from typing import Any

import httpx

from app.agent_framework.config import BackoffConfig, CircuitBreakerConfig
from app.agent_framework.reliability import CircuitBreaker, ExponentialBackoffPolicy
from app.core.exceptions import IFIException

logger = logging.getLogger(__name__)


class FrankfurterApiError(IFIException):
    """Raised on Frankfurter API transport or non-2xx errors."""

    def __init__(
        self,
        message: str,
        status_code: int = 502,
        error_code: str = "frankfurter_api_error",
        details: Any = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            error_code=error_code,
            details=details,
        )


class FrankfurterRateLimitError(FrankfurterApiError):
    """Raised when Frankfurter API returns HTTP 429."""

    def __init__(self, message: str, retry_after_seconds: int | None = None) -> None:
        super().__init__(
            message=message,
            status_code=429,
            error_code="frankfurter_rate_limited",
            details={"retry_after_seconds": retry_after_seconds},
        )
        self.retry_after_seconds = retry_after_seconds


class FrankfurterClient:
    """Async REST client for https://api.frankfurter.dev/v2."""

    def __init__(
        self,
        base_url: str = "https://api.frankfurter.dev",
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout_seconds,
            headers={"Accept": "application/json", "User-Agent": "IFI-FX-Client/1.0"},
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
            "frankfurter_v2_rest",
            CircuitBreakerConfig(failure_threshold=5, recovery_timeout_seconds=30.0),
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if not self.circuit_breaker.allow_request():
            raise FrankfurterApiError(
                "Frankfurter circuit breaker is open.",
                status_code=503,
                error_code="frankfurter_circuit_open",
            )

        attempt = 0
        while True:
            attempt += 1
            try:
                response = await self._client.get(path, params=params)
                if response.status_code == 429:
                    retry_raw = response.headers.get("Retry-After")
                    retry_after = (
                        int(retry_raw) if retry_raw and retry_raw.isdigit() else None
                    )
                    self.circuit_breaker.record_failure()
                    if not self.backoff.can_retry(attempt):
                        raise FrankfurterRateLimitError(
                            "Frankfurter API rate limit exceeded (HTTP 429).",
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
                    raise FrankfurterApiError(
                        f"Frankfurter server error HTTP {response.status_code}.",
                        status_code=502,
                    )

                if response.status_code >= 400:
                    raise FrankfurterApiError(
                        f"Frankfurter client error HTTP {response.status_code}: {response.text}",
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
                raise FrankfurterApiError(
                    f"Frankfurter transport error: {exc}",
                    status_code=503,
                    error_code="frankfurter_transport_error",
                ) from exc

    async def get_currencies(self) -> list[dict[str, Any]]:
        return await self._get("/v2/currencies")

    async def get_providers(self) -> list[dict[str, Any]]:
        return await self._get("/v2/providers")

    async def get_coverage(self) -> dict[str, Any]:
        return await self._get("/v2/coverage")

    async def get_rates(
        self,
        *,
        base: str | None = None,
        quotes: list[str] | None = None,
        on_date: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        expand_providers: bool = False,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if base:
            params["base"] = base.strip().upper()
        if quotes:
            params["quotes"] = ",".join(q.strip().upper() for q in quotes if q.strip())
        if on_date:
            params["date"] = on_date
        if from_date:
            params["from"] = from_date
        if to_date:
            params["to"] = to_date
        if expand_providers:
            params["expand"] = "providers"
        return await self._get("/v2/rates", params=params or None)

    async def get_pair_rate(
        self,
        *,
        base: str,
        quote: str,
        on_date: str | None = None,
        expand_providers: bool = False,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if on_date:
            params["date"] = on_date
        if expand_providers:
            params["expand"] = "providers"
        return await self._get(
            f"/v2/rate/{base.strip().upper()}/{quote.strip().upper()}",
            params=params or None,
        )

    async def get_provider_rates(
        self,
        *,
        provider_key: str,
        base: str | None = None,
        quotes: list[str] | None = None,
        on_date: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if base:
            params["base"] = base.strip().upper()
        if quotes:
            params["quotes"] = ",".join(q.strip().upper() for q in quotes if q.strip())
        if on_date:
            params["date"] = on_date
        if from_date:
            params["from"] = from_date
        if to_date:
            params["to"] = to_date
        return await self._get(
            f"/v2/providers/{provider_key.strip().lower()}/rates",
            params=params or None,
        )

