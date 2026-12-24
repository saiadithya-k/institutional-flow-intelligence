"""Asynchronous read-only HTTP client for Upstox V2/V3 market data APIs."""

import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
import logging
from typing import Any
from urllib.parse import quote

import httpx

from app.agent_framework.config import BackoffConfig
from app.agent_framework.reliability import ExponentialBackoffPolicy
from app.core.exceptions import IFIException
from app.market_data.providers.upstox.constants import (
    UPSTOX_DEFAULT_BASE_URL,
    UPSTOX_POLICY_URL,
)
from app.market_data.providers.upstox.schemas import (
    UpstoxAuthValidationResult,
    UpstoxCandle,
)
from app.market_data.providers.upstox.validators import (
    normalize_upstox_timestamp,
    redact_upstox_secrets,
    validate_historical_interval,
    validate_upstox_candle,
)

logger = logging.getLogger(__name__)


class UpstoxClientError(IFIException):
    """Sanitized Upstox API error (never exposes Analytics Token)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        error_code: str = "upstox_api_error",
        details: Any = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            error_code=error_code,
            details=details,
        )


class UpstoxClient:
    """Read-only async client for Upstox Analytics Token validation, V3 candles, and V3 feed auth."""

    def __init__(
        self,
        *,
        base_url: str = UPSTOX_DEFAULT_BASE_URL,
        analytics_token: str | None = None,
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._token = analytics_token.strip() if analytics_token else None
        self.timeout_seconds = timeout_seconds
        self.backoff = ExponentialBackoffPolicy(
            BackoffConfig(
                initial_delay_seconds=0.5,
                max_delay_seconds=8.0,
                multiplier=2.0,
                max_retries=max_retries,
            )
        )
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout_seconds,
            follow_redirects=True,
        )

    @property
    def has_token(self) -> bool:
        """Return True if an Analytics Token is configured (without exposing it)."""
        return bool(self._token)

    async def aclose(self) -> None:
        """Close the underlying httpx client if owned."""
        if self._owns_client:
            await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        if not self._token:
            raise UpstoxClientError(
                "Upstox Analytics Token is not configured.",
                status_code=401,
                error_code="upstox_token_missing",
            )
        return {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._token}",
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        attempt = 0
        while True:
            attempt += 1
            try:
                response = await self._client.request(
                    method,
                    path,
                    params=params,
                    headers=self._headers(),
                    follow_redirects=True,
                )
            except httpx.TimeoutException as exc:
                if self.backoff.can_retry(attempt):
                    await asyncio.sleep(self.backoff.compute_delay(attempt))
                    continue
                raise UpstoxClientError(
                    redact_upstox_secrets(f"Upstox request timed out: {exc}", self._token),
                    status_code=504,
                    error_code="upstox_timeout",
                ) from exc
            except httpx.HTTPError as exc:
                if self.backoff.can_retry(attempt):
                    await asyncio.sleep(self.backoff.compute_delay(attempt))
                    continue
                raise UpstoxClientError(
                    redact_upstox_secrets(f"Upstox HTTP error: {exc}", self._token),
                    status_code=502,
                    error_code="upstox_http_error",
                ) from exc

            if response.status_code == 401:
                raise UpstoxClientError(
                    "Upstox Analytics Token is invalid or expired.",
                    status_code=401,
                    error_code="upstox_invalid_or_expired_token",
                )
            if response.status_code == 403:
                raise UpstoxClientError(
                    "Upstox access forbidden for this endpoint or account tier.",
                    status_code=403,
                    error_code="upstox_forbidden",
                )
            if response.status_code == 429 or response.status_code >= 500:
                if self.backoff.can_retry(attempt):
                    retry_after = response.headers.get("Retry-After")
                    delay = (
                        min(float(retry_after), 10.0)
                        if retry_after and retry_after.replace(".", "", 1).isdigit()
                        else self.backoff.compute_delay(attempt)
                    )
                    await asyncio.sleep(delay)
                    continue
                raise UpstoxClientError(
                    f"Upstox rate limit or upstream error (HTTP {response.status_code}).",
                    status_code=429 if response.status_code == 429 else 502,
                    error_code="upstox_rate_limited" if response.status_code == 429 else "upstox_upstream_error",
                )
            if response.status_code >= 400:
                raise UpstoxClientError(
                    f"Upstox API rejected request (HTTP {response.status_code}).",
                    status_code=response.status_code,
                    error_code="upstox_bad_request",
                )
            return response.json()

    async def validate_analytics_token(self) -> UpstoxAuthValidationResult:
        """Validate the configured Analytics Token using read-only GET /v2/user/profile."""
        if not self._token:
            return UpstoxAuthValidationResult(
                valid=False,
                error_code="upstox_token_missing",
                message="UPSTOX_ANALYTICS_TOKEN is not configured.",
            )
        try:
            payload = await self._request("GET", "/v3/feed/market-data-feed/authorize")
            data = payload.get("data") or {}
            has_uri = bool(data.get("authorizedRedirectUri") or data.get("authorized_redirect_uri"))
            return UpstoxAuthValidationResult(
                valid=has_uri,
                user_id=None,
                user_name=None,
                exchanges=["NSE", "BSE"],
                is_active=has_uri,
                read_only=True,
                message="Analytics Token validated via read-only V3 feed authorize check.",
            )
        except UpstoxClientError as exc:
            return UpstoxAuthValidationResult(
                valid=False,
                error_code=exc.error_code,
                message=exc.message,
            )

    async def get_market_feed_authorized_uri(self) -> str:
        """Fetch an authorized Market Data Feed V3 WebSocket URI."""
        payload = await self._request("GET", "/v3/feed/market-data-feed/authorize")
        uri = (payload.get("data") or {}).get("authorized_redirect_uri") or (
            payload.get("data") or {}
        ).get("authorizedRedirectUri")
        if not uri:
            raise UpstoxClientError(
                "Upstox V3 feed authorize response missing authorized_redirect_uri.",
                status_code=502,
                error_code="upstox_missing_ws_uri",
            )
        return str(uri)

    async def get_historical_candles_v3(
        self,
        *,
        instrument_key: str,
        unit: str,
        interval: int,
        to_date: date,
        from_date: date | None = None,
    ) -> list[UpstoxCandle]:
        """Fetch Historical Candle Data V3 and normalize timestamps to UTC + IST."""
        validate_historical_interval(unit, interval)
        encoded_key = quote(instrument_key, safe="")
        if from_date is not None:
            path = f"/v3/historical-candle/{encoded_key}/{unit}/{interval}/{to_date.isoformat()}/{from_date.isoformat()}"
        else:
            path = f"/v3/historical-candle/{encoded_key}/{unit}/{interval}/{to_date.isoformat()}"
        payload = await self._request("GET", path)
        return self._parse_candles(
            instrument_key=instrument_key,
            interval_label=f"{interval}{unit[0]}",
            raw_candles=(payload.get("data") or {}).get("candles") or [],
        )

    async def get_intraday_candles_v3(
        self,
        *,
        instrument_key: str,
        unit: str,
        interval: int,
    ) -> list[UpstoxCandle]:
        """Fetch Intraday Candle Data V3 for the current trading session."""
        validate_historical_interval(unit, interval)
        encoded_key = quote(instrument_key, safe="")
        path = f"/v3/historical-candle/intraday/{encoded_key}/{unit}/{interval}"
        payload = await self._request("GET", path)
        return self._parse_candles(
            instrument_key=instrument_key,
            interval_label=f"{interval}{unit[0]}",
            raw_candles=(payload.get("data") or {}).get("candles") or [],
        )

    async def get_market_quotes(self, *, instrument_keys: list[str]) -> dict[str, Any]:
        """Fetch full market quotes via GET /v2/market-quote/quotes."""
        if not instrument_keys:
            return {}
        payload = await self._request(
            "GET",
            "/v2/market-quote/quotes",
            params={"instrument_key": ",".join(instrument_keys)},
        )
        return dict(payload.get("data") or {})

    async def get_ltp_quotes(self, *, instrument_keys: list[str]) -> dict[str, Any]:
        """Fetch LTP quotes via GET /v2/market-quote/ltp."""
        if not instrument_keys:
            return {}
        payload = await self._request(
            "GET",
            "/v2/market-quote/ltp",
            params={"instrument_key": ",".join(instrument_keys)},
        )
        return dict(payload.get("data") or {})

    @staticmethod
    def _parse_candles(
        *,
        instrument_key: str,
        interval_label: str,
        raw_candles: list[list[Any]],
    ) -> list[UpstoxCandle]:
        received_at = datetime.now(timezone.utc)
        parsed: list[UpstoxCandle] = []
        for row in raw_candles:
            if len(row) < 6:
                raise ValueError(f"Malformed Upstox candle row for {instrument_key}: {row}")
            dt_utc, dt_ist = normalize_upstox_timestamp(row[0])
            candle = UpstoxCandle(
                instrument_key=instrument_key,
                interval=interval_label,
                open_time_utc=dt_utc,
                exchange_timestamp_ist=dt_ist,
                open=Decimal(str(row[1])),
                high=Decimal(str(row[2])),
                low=Decimal(str(row[3])),
                close=Decimal(str(row[4])),
                volume=int(row[5]),
                open_interest=int(row[6]) if len(row) > 6 and row[6] is not None else 0,
                received_timestamp=received_at,
                entitlement_reference=UPSTOX_POLICY_URL,
            )
            validate_upstox_candle(candle)
            parsed.append(candle)
        return parsed
