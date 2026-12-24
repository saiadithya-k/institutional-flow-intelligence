"""Unit tests for FredClient, FredProvider, secret redaction, and reliability."""

from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.core.config import Settings
from app.market_data.providers.fred.client import (
    FredApiError,
    FredClient,
    FredConfigurationError,
    FredRateLimitError,
    redact_secret,
)
from app.market_data.providers.fred.provider import FredProvider


def _settings(*, enabled: bool = True, api_key: str | None = "test_secret_key_123") -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://test:test@localhost:5432/test",
        REDIS_URL="redis://localhost:6379/0",
        FRED_ENABLED=enabled,
        FRED_API_KEY=api_key,
    )


async def test_fred_missing_api_key_and_secret_redaction() -> None:
    """Missing API key raises FredConfigurationError; errors redact any key."""
    provider_no_key = FredProvider(settings=_settings(enabled=True, api_key=None))
    health = await provider_no_key.health_check()
    assert health["healthy"] is False
    assert health["configured"] is False
    with pytest.raises(FredConfigurationError):
        await provider_no_key.get_series_metadata("DFF")
    await provider_no_key.client.aclose()

    redacted = redact_secret(
        "https://api.stlouisfed.org/fred/series?series_id=DFF&api_key=my_secret_abc&file_type=json",
        "my_secret_abc",
    )
    assert "my_secret_abc" not in redacted
    assert "***REDACTED***" in redacted


async def test_fred_provider_parses_series_observations_vintages_and_releases() -> None:
    """Provider parses series, '.' missing observations, search, vintages, and releases."""

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/fred/series":
            return httpx.Response(
                200,
                json={
                    "seriess": [
                        {
                            "id": "DFF",
                            "title": "Federal Funds Effective Rate",
                            "observation_start": "1954-07-01",
                            "observation_end": "2026-12-09",
                            "frequency": "Daily",
                            "frequency_short": "D",
                            "units": "Percent",
                            "units_short": "%",
                            "seasonal_adjustment": "Not Seasonally Adjusted",
                            "seasonal_adjustment_short": "NSA",
                            "popularity": 99,
                            "last_updated": "2026-12-09 15:11:02-06",
                        }
                    ]
                },
            )
        if p == "/fred/series/observations":
            return httpx.Response(
                200,
                json={
                    "realtime_start": "2026-12-10",
                    "realtime_end": "2026-12-10",
                    "units": "lin",
                    "output_type": 1,
                    "count": 2,
                    "offset": 0,
                    "limit": 10000,
                    "observations": [
                        {"date": "2026-12-08", "value": "4.33", "realtime_start": "2026-12-10", "realtime_end": "2026-12-10"},
                        {"date": "2026-12-09", "value": ".", "realtime_start": "2026-12-10", "realtime_end": "2026-12-10"},
                    ],
                },
            )
        if p == "/fred/series/search":
            return httpx.Response(
                200,
                json={
                    "seriess": [
                        {
                            "id": "CPIAUCSL",
                            "title": "Consumer Price Index",
                            "frequency": "Monthly",
                            "frequency_short": "M",
                            "units": "Index 1982-1984=100",
                            "units_short": "Index",
                            "seasonal_adjustment": "Seasonally Adjusted",
                            "seasonal_adjustment_short": "SA",
                        }
                    ]
                },
            )
        if p == "/fred/series/vintagedates":
            return httpx.Response(200, json={"vintage_dates": ["2026-12-01", "2026-12-10"]})
        if p == "/fred/releases":
            return httpx.Response(200, json={"releases": [{"id": 10, "name": "Consumer Price Index"}]})
        return httpx.Response(404, json={})

    http_client = httpx.AsyncClient(
        base_url="https://api.stlouisfed.org/fred",
        transport=httpx.MockTransport(handler),
    )
    provider = FredProvider(
        settings=_settings(),
        client=FredClient(api_key="secret_k", http_client=http_client),
    )

    meta = await provider.get_series_metadata("DFF")
    assert meta.series_id == "DFF"
    assert meta.frequency_short == "D"

    page = await provider.get_observations(series_id="DFF")
    assert len(page.observations) == 2
    assert page.observations[0].value == Decimal("4.33")
    assert page.observations[1].value is None
    assert page.observations[1].is_missing is True

    search = await provider.search_series(search_text="CPI")
    assert search[0].series_id == "CPIAUCSL"

    vintages = await provider.get_vintage_dates(series_id="DFF")
    assert vintages == [date(2026, 12, 1), date(2026, 12, 10)]

    releases = await provider.get_releases()
    assert releases[0].name == "Consumer Price Index"

    await http_client.aclose()


async def test_fred_client_rate_limit_and_5xx_never_leak_key() -> None:
    """HTTP 429/5xx errors do not leak FRED_API_KEY."""
    secret = "super_secret_fred_key_999"

    def handler_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "15"})

    c429 = FredClient(
        api_key=secret,
        http_client=httpx.AsyncClient(
            base_url="https://api.stlouisfed.org/fred",
            transport=httpx.MockTransport(handler_429),
        ),
        max_retries=0,
    )
    with pytest.raises(FredRateLimitError) as exc_429:
        await c429.get_releases()
    assert secret not in str(exc_429.value)
    assert exc_429.value.retry_after_seconds == 15
    await c429.aclose()

    def handler_400(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text=f"Bad request with api_key={secret}")

    c400 = FredClient(
        api_key=secret,
        http_client=httpx.AsyncClient(
            base_url="https://api.stlouisfed.org/fred",
            transport=httpx.MockTransport(handler_400),
        ),
        max_retries=0,
    )
    with pytest.raises(FredApiError) as exc_400:
        await c400.get_series("BAD")
    assert secret not in exc_400.value.message
    await c400.aclose()

