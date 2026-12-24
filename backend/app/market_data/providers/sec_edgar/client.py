"""Asynchronous HTTP client for SEC EDGAR public APIs with fair-access rate limiting."""

import asyncio
import logging
from typing import Any

import httpx

from app.agent_framework.config import BackoffConfig, CircuitBreakerConfig
from app.agent_framework.reliability import CircuitBreaker, ExponentialBackoffPolicy
from app.core.exceptions import IFIException
from app.market_data.providers.sec_edgar.rate_limiter import SharedSecRateLimiter
from app.market_data.providers.sec_edgar.validators import normalize_cik

logger = logging.getLogger(__name__)


class SecEdgarConfigurationError(IFIException):
    """Raised when SEC EDGAR is enabled/called without a descriptive User-Agent."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message=message,
            status_code=400,
            error_code="sec_edgar_not_configured",
        )


class SecEdgarApiError(IFIException):
    """Raised on SEC EDGAR transport or non-2xx HTTP errors."""

    def __init__(
        self,
        message: str,
        status_code: int = 502,
        error_code: str = "sec_edgar_api_error",
        details: Any = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            error_code=error_code,
            details=details,
        )


class SecEdgarRateLimitError(SecEdgarApiError):
    """Raised when SEC EDGAR returns HTTP 429."""

    def __init__(self, message: str, retry_after_seconds: int | None = None) -> None:
        super().__init__(
            message=message,
            status_code=429,
            error_code="sec_edgar_rate_limited",
            details={"retry_after_seconds": retry_after_seconds},
        )
        self.retry_after_seconds = retry_after_seconds


class SecEdgarClient:
    """Async HTTP client for data.sec.gov and www.sec.gov."""

    def __init__(
        self,
        *,
        user_agent: str,
        contact_email: str,
        data_base_url: str = "https://data.sec.gov",
        web_base_url: str = "https://www.sec.gov",
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        rate_limiter: SharedSecRateLimiter | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.user_agent_app = user_agent.strip()
        self.contact_email = contact_email.strip()
        self.data_base_url = data_base_url.rstrip("/")
        self.web_base_url = web_base_url.rstrip("/")
        self.rate_limiter = rate_limiter or SharedSecRateLimiter(5.0)
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            timeout=timeout_seconds,
            follow_redirects=True,
        )
        self.backoff = ExponentialBackoffPolicy(
            BackoffConfig(
                initial_delay_seconds=1.0,
                max_delay_seconds=20.0,
                multiplier=2.0,
                max_retries=max_retries,
            )
        )
        self.circuit_breaker = CircuitBreaker(
            "sec_edgar_rest",
            CircuitBreakerConfig(failure_threshold=5, recovery_timeout_seconds=30.0),
        )

    @property
    def has_valid_user_agent(self) -> bool:
        return bool(self.user_agent_app and self.contact_email and "@" in self.contact_email)

    @property
    def formatted_user_agent(self) -> str:
        if not self.has_valid_user_agent:
            raise SecEdgarConfigurationError(
                "SEC_EDGAR_USER_AGENT and SEC_EDGAR_CONTACT_EMAIL must be configured "
                "with a descriptive identity and valid email before calling SEC EDGAR."
            )
        return f"{self.user_agent_app} ({self.contact_email})"

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _get(self, url: str, *, expect_json: bool = True) -> Any:
        ua = self.formatted_user_agent
        if not self.circuit_breaker.allow_request():
            raise SecEdgarApiError(
                "SEC EDGAR circuit breaker is open.",
                status_code=503,
                error_code="sec_edgar_circuit_open",
            )

        attempt = 0
        while True:
            attempt += 1
            await self.rate_limiter.acquire()
            headers: dict[str, str] = {
                "User-Agent": ua,
                "Accept": "application/json" if expect_json else "*/*",
            }
            cached = self.rate_limiter.get_cached(url)
            if cached is not None:
                if cached.etag:
                    headers["If-None-Match"] = cached.etag
                if cached.last_modified:
                    headers["If-Modified-Since"] = cached.last_modified

            try:
                response = await self._client.get(url, headers=headers)

                if response.status_code == 304 and cached is not None:
                    self.rate_limiter.cache_hits += 1
                    self.circuit_breaker.record_success()
                    return cached.payload

                if response.status_code == 429:
                    retry_raw = response.headers.get("Retry-After")
                    retry_after = (
                        int(retry_raw) if retry_raw and retry_raw.isdigit() else None
                    )
                    self.circuit_breaker.record_failure()
                    if not self.backoff.can_retry(attempt):
                        raise SecEdgarRateLimitError(
                            "SEC EDGAR rate limit exceeded (HTTP 429).",
                            retry_after_seconds=retry_after,
                        )
                    delay = float(
                        retry_after
                        if retry_after is not None
                        else self.backoff.compute_delay(attempt)
                    )
                    await asyncio.sleep(min(delay, 20.0))
                    continue

                if response.status_code >= 500:
                    self.circuit_breaker.record_failure()
                    if self.backoff.can_retry(attempt):
                        await asyncio.sleep(self.backoff.compute_delay(attempt))
                        continue
                    raise SecEdgarApiError(
                        f"SEC EDGAR server error HTTP {response.status_code}.",
                        status_code=502,
                    )

                if response.status_code == 403:
                    raise SecEdgarApiError(
                        "SEC EDGAR rejected request (HTTP 403). Verify User-Agent and rate limits.",
                        status_code=403,
                        error_code="sec_edgar_forbidden",
                    )

                if response.status_code >= 400:
                    raise SecEdgarApiError(
                        f"SEC EDGAR client error HTTP {response.status_code}.",
                        status_code=response.status_code,
                        details={"url": url, "status_code": response.status_code},
                    )

                self.circuit_breaker.record_success()
                payload = response.json() if expect_json else response.text
                self.rate_limiter.put_cached(
                    url,
                    etag=response.headers.get("ETag"),
                    last_modified=response.headers.get("Last-Modified"),
                    payload=payload,
                )
                return payload

            except (httpx.TimeoutException, httpx.TransportError) as exc:
                self.circuit_breaker.record_failure()
                if self.backoff.can_retry(attempt):
                    await asyncio.sleep(self.backoff.compute_delay(attempt))
                    continue
                raise SecEdgarApiError(
                    f"SEC EDGAR transport error: {exc}",
                    status_code=503,
                    error_code="sec_edgar_transport_error",
                ) from exc

    async def get_company_submissions(self, cik: str | int) -> dict[str, Any]:
        norm = normalize_cik(cik)
        return await self._get(f"{self.data_base_url}/submissions/CIK{norm}.json")

    async def get_submissions_file(self, filename: str) -> dict[str, Any]:
        clean = filename.strip().lstrip("/")
        return await self._get(f"{self.data_base_url}/submissions/{clean}")

    async def get_company_facts(self, cik: str | int) -> dict[str, Any]:
        norm = normalize_cik(cik)
        return await self._get(f"{self.data_base_url}/api/xbrl/companyfacts/CIK{norm}.json")

    async def get_company_concept(
        self, cik: str | int, taxonomy: str, tag: str
    ) -> dict[str, Any]:
        norm = normalize_cik(cik)
        return await self._get(
            f"{self.data_base_url}/api/xbrl/companyconcept/CIK{norm}/{taxonomy}/{tag}.json"
        )

    async def get_xbrl_frame(
        self, taxonomy: str, tag: str, unit: str, period: str
    ) -> dict[str, Any]:
        return await self._get(
            f"{self.data_base_url}/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{period}.json"
        )

    async def get_company_tickers(self) -> dict[str, Any]:
        return await self._get(f"{self.web_base_url}/files/company_tickers.json")

    async def fetch_archive_text(self, url: str) -> str:
        return await self._get(url, expect_json=False)

