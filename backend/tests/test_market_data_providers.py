"""Tests for MarketDataProvider abstract contract and ProviderRegistry."""

import pytest

from app.market_data.domain.enums import Market
from app.market_data.providers.base import MarketDataProvider
from app.market_data.providers.contracts import (
    DiscoveredInstrumentRecord,
    InstrumentDiscoveryPage,
    InstrumentDiscoveryRequest,
    InstrumentMetadataRequest,
    ProviderCapability,
    ProviderHealthInfo,
)
from app.market_data.providers.registry import ProviderNotFoundError, ProviderRegistry


class SyntheticTestProvider(MarketDataProvider):
    """Synthetic provider adapter for isolated unit tests."""

    def __init__(self, code: str = "synthetic_feed", exchanges: list[str] | None = None) -> None:
        self._code = code
        self._exchanges = exchanges or ["NSE", "NASDAQ"]

    @property
    def provider_code(self) -> str:
        return self._code

    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_code=self._code,
            provider_name="Synthetic Test Provider",
            supported_markets=[Market.INDIA, Market.UNITED_STATES],
            supported_exchanges=self._exchanges,
        )

    async def health_check(self) -> ProviderHealthInfo:
        return ProviderHealthInfo(provider_code=self._code, healthy=True, latency_ms=1.0)

    async def discover_instruments(
        self, request: InstrumentDiscoveryRequest
    ) -> InstrumentDiscoveryPage:
        return InstrumentDiscoveryPage(records=[], has_more=False)

    async def get_instrument_metadata(
        self, request: InstrumentMetadataRequest
    ) -> DiscoveredInstrumentRecord | None:
        return None


def test_provider_cannot_instantiate_abstract_base() -> None:
    """MarketDataProvider cannot be instantiated directly."""
    with pytest.raises(TypeError):
        MarketDataProvider()  # type: ignore[abstract]


def test_provider_registry_lifecycle_and_duplicate_protection() -> None:
    """ProviderRegistry registers, lists, validates exchanges, and rejects duplicates."""
    registry = ProviderRegistry()
    provider = SyntheticTestProvider("test_prov", ["NSE", "BINANCE"])

    registry.register(provider)
    assert registry.get("TEST_PROV") is provider
    assert len(registry.list_capabilities()) == 1
    assert registry.supports_exchange("test_prov", "nse") is True
    assert registry.supports_exchange("test_prov", "NYSE") is False

    with pytest.raises(ValueError):
        registry.register(provider)

    with pytest.raises(ProviderNotFoundError):
        registry.require("nonexistent_provider")

    removed = registry.unregister("test_prov")
    assert removed is provider
    assert registry.get("test_prov") is None

