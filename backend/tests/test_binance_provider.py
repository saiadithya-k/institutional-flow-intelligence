"""Tests for BinanceSpotProvider, REST client, rate limits, and Spot discovery."""

from decimal import Decimal

import httpx
import pytest

from app.core.config import Settings
from app.market_data.domain.enums import AssetClass, InstrumentStatus, Market
from app.market_data.providers.binance.client import (
    BinanceRateLimitError,
    BinanceRestClient,
)
from app.market_data.providers.binance.provider import BinanceSpotProvider
from app.market_data.providers.binance.schemas import BinanceDiscoveryFilterMode
from app.market_data.providers.contracts import InstrumentDiscoveryRequest
from app.market_data.providers.registry import ProviderRegistry


def _settings(enabled: bool = True) -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://test:test@localhost:5432/test",
        REDIS_URL="redis://localhost:6379/0",
        BINANCE_ENABLED=enabled,
        BINANCE_INITIAL_SYMBOLS=["BTCUSDT", "ETHUSDT"],
    )


def _sample_exchange_info() -> dict:
    return {
        "timezone": "UTC",
        "serverTime": 1733800000000,
        "symbols": [
            {
                "symbol": "BTCUSDT",
                "status": "TRADING",
                "baseAsset": "BTC",
                "quoteAsset": "USDT",
                "isSpotTradingAllowed": True,
                "permissions": ["SPOT"],
                "filters": [
                    {"filterType": "PRICE_FILTER", "tickSize": "0.01000000"},
                    {"filterType": "LOT_SIZE", "minQty": "0.00001000", "stepSize": "0.00001000"},
                ],
            },
            {
                "symbol": "ETHBTC",
                "status": "BREAK",
                "baseAsset": "ETH",
                "quoteAsset": "BTC",
                "isSpotTradingAllowed": True,
                "permissions": ["SPOT"],
                "filters": [],
            },
            {
                "symbol": "BTCUSDT_FUT",
                "status": "TRADING",
                "baseAsset": "BTC",
                "quoteAsset": "USDT",
                "isSpotTradingAllowed": False,
                "permissions": ["MARGIN"],
                "filters": [],
            },
        ],
    }


def test_binance_provider_registration_and_capabilities() -> None:
    """BinanceSpotProvider registers cleanly and exposes non-sensitive capabilities."""
    provider = BinanceSpotProvider(settings=_settings(enabled=False))
    registry = ProviderRegistry()
    registry.register(provider)

    caps = registry.require("binance_spot").capabilities()
    assert caps.provider_code == "binance_spot"
    assert caps.supported_markets == [Market.CRYPTO]
    assert caps.supported_exchanges == ["BINANCE"]
    assert caps.is_enabled is False


async def test_binance_exchange_info_and_spot_filtering() -> None:
    """Spot discovery filters out non-Spot symbols and maps metadata accurately."""
    payload = _sample_exchange_info()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=payload,
            headers={"X-MBX-USED-WEIGHT-1M": "20"},
        )

    http_client = httpx.AsyncClient(
        base_url="https://data-api.binance.vision",
        transport=httpx.MockTransport(handler),
    )
    rest_client = BinanceRestClient(http_client=http_client)
    provider = BinanceSpotProvider(
        settings=_settings(enabled=True),
        rest_client=rest_client,
        filter_mode=BinanceDiscoveryFilterMode.ALL_ELIGIBLE,
    )

    page = await provider.discover_instruments(
        InstrumentDiscoveryRequest(exchange_code="BINANCE", page_size=50)
    )
    symbols = {r.symbol: r for r in page.records}
    assert set(symbols.keys()) == {"BTCUSDT", "ETHBTC"}
    assert "BTCUSDT_FUT" not in symbols

    btc = symbols["BTCUSDT"]
    assert btc.market == Market.CRYPTO
    assert btc.asset_class == AssetClass.CRYPTO_SPOT
    assert btc.base_asset == "BTC"
    assert btc.quote_asset == "USDT"
    assert btc.tick_size == Decimal("0.01000000")
    assert btc.lot_size == Decimal("0.00001000")
    assert btc.status == InstrumentStatus.ACTIVE
    assert symbols["ETHBTC"].status == InstrumentStatus.SUSPENDED
    assert rest_client.rate_limit_state.used_weight_1m == 20

    with pytest.raises(ValueError):
        await provider.discover_instruments(InstrumentDiscoveryRequest(exchange_code="NSE"))

    await http_client.aclose()


async def test_binance_rate_limit_429_raises_after_bounded_retries() -> None:
    """HTTP 429 / 418 triggers BinanceRateLimitError and updates telemetry."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            418,
            json={"code": -1003, "msg": "Too many requests"},
            headers={"Retry-After": "120"},
        )

    http_client = httpx.AsyncClient(
        base_url="https://data-api.binance.vision",
        transport=httpx.MockTransport(handler),
    )
    rest_client = BinanceRestClient(http_client=http_client, max_retries=1)

    with pytest.raises(BinanceRateLimitError) as exc_info:
        await rest_client.ping()

    assert exc_info.value.retry_after_seconds == 120
    assert rest_client.rate_limit_state.total_rate_limit_hits == 1
    assert rest_client.rate_limit_state.retry_after_seconds == 120
    await http_client.aclose()

