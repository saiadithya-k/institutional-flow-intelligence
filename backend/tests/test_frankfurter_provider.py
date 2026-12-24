"""Unit tests for FrankfurterClient, FrankfurterProvider, and reliability handling."""

from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.core.config import Settings
from app.market_data.providers.frankfurter.client import (
    FrankfurterApiError,
    FrankfurterClient,
    FrankfurterRateLimitError,
)
from app.market_data.providers.frankfurter.constants import FxSourceMode
from app.market_data.providers.frankfurter.provider import FrankfurterProvider
from app.market_data.providers.frankfurter.validators import (
    FxValidationError,
    parse_rate_observation,
)


def _settings(enabled: bool = True) -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://test:test@localhost:5432/test",
        REDIS_URL="redis://localhost:6379/0",
        FRANKFURTER_ENABLED=enabled,
    )


async def test_frankfurter_provider_currencies_rates_and_attribution() -> None:
    """Provider parses v2 currencies, blended attribution, and source-specific ECB rates."""

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/v2/currencies":
            return httpx.Response(
                200,
                json=[
                    {"iso_code": "USD", "iso_numeric": 840, "name": "United States Dollar", "symbol": "$", "type": "fiat"},
                    {"iso_code": "INR", "iso_numeric": 356, "name": "Indian Rupee", "symbol": "₹", "type": "fiat"},
                ],
            )
        if p == "/v2/rates":
            return httpx.Response(
                200,
                json=[
                    {
                        "date": "2026-12-10",
                        "base": "USD",
                        "quote": "INR",
                        "rate": 92.44,
                        "providers": [
                            {"key": "BAM", "date": "2026-12-08", "rate": 92.53},
                            {"key": "ECB", "date": "2026-12-09", "rate": 92.50, "excluded": False},
                        ],
                    }
                ],
            )
        if p == "/v2/providers/ecb/rates":
            return httpx.Response(
                200,
                json=[{"date": "2026-12-09", "base": "USD", "quote": "INR", "rate": 92.5}],
            )
        if p == "/v2/coverage":
            return httpx.Response(
                200,
                json={"base": "EUR", "quotes": None, "providers": None, "start_date": "1999-01-01", "end_date": "2026-12-10"},
            )
        return httpx.Response(404, json={})

    http_client = httpx.AsyncClient(
        base_url="https://api.frankfurter.dev",
        transport=httpx.MockTransport(handler),
    )
    provider = FrankfurterProvider(
        settings=_settings(),
        client=FrankfurterClient(http_client=http_client),
    )

    assert provider.provider_code == "frankfurter"
    assert provider.capabilities()["executable_quotes"] is False

    currencies = await provider.get_currencies()
    assert [c.iso_code for c in currencies] == ["USD", "INR"]

    blended = await provider.get_latest_rates(
        base="USD", quotes=["INR"], expand_providers=True
    )
    assert len(blended) == 1
    assert blended[0].source_mode == FxSourceMode.FRANKFURTER_BLENDED
    assert blended[0].rate == Decimal("92.44")
    assert len(blended[0].contributing_providers) == 2

    ecb = await provider.get_latest_rates(
        base="USD", quotes=["INR"], source_provider="ecb"
    )
    assert ecb[0].source_mode == FxSourceMode.FRANKFURTER_ECB
    assert ecb[0].source_provider == "ecb"
    assert ecb[0].rate_date == date(2026, 12, 9)

    await http_client.aclose()


def test_fx_validators_reject_bad_inputs() -> None:
    """Invalid currency codes, identical base/quote, and non-positive rates fail."""
    with pytest.raises(FxValidationError):
        parse_rate_observation({"base": "USD", "quote": "USD", "date": "2026-12-10", "rate": 1.0})

    with pytest.raises(FxValidationError):
        parse_rate_observation({"base": "USD", "quote": "INR", "date": "2026-12-10", "rate": -5})

    with pytest.raises(FxValidationError):
        parse_rate_observation({"base": "USD!", "quote": "INR", "date": "2026-12-10", "rate": 92.0})


async def test_frankfurter_client_rate_limit_and_5xx_retries() -> None:
    """HTTP 429 Retry-After and 5xx respect bounded retries."""

    def handler_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "10"})

    client_429 = FrankfurterClient(
        http_client=httpx.AsyncClient(
            base_url="https://api.frankfurter.dev",
            transport=httpx.MockTransport(handler_429),
        ),
        max_retries=0,
    )
    with pytest.raises(FrankfurterRateLimitError) as exc_info:
        await client_429.get_coverage()
    assert exc_info.value.retry_after_seconds == 10
    await client_429.aclose()

    def handler_503(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Upstream down")

    client_503 = FrankfurterClient(
        http_client=httpx.AsyncClient(
            base_url="https://api.frankfurter.dev",
            transport=httpx.MockTransport(handler_503),
        ),
        max_retries=1,
    )
    client_503.backoff.config.initial_delay_seconds = 0.01
    with pytest.raises(FrankfurterApiError):
        await client_503.get_coverage()
    await client_503.aclose()

