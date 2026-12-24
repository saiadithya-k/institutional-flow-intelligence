"""Abstract base contract for market data provider adapters."""

from abc import ABC, abstractmethod

from app.market_data.providers.contracts import (
    DiscoveredInstrumentRecord,
    InstrumentDiscoveryPage,
    InstrumentDiscoveryRequest,
    InstrumentMetadataRequest,
    ProviderCapability,
    ProviderHealthInfo,
)


class MarketDataProvider(ABC):
    """Provider-independent interface for future market data adapters."""

    @property
    @abstractmethod
    def provider_code(self) -> str:
        """Unique lowercase provider identifier (e.g. 'alpaca', 'binance')."""

    @abstractmethod
    def capabilities(self) -> ProviderCapability:
        """Return provider identity, supported markets, and supported exchanges."""

    @abstractmethod
    async def health_check(self) -> ProviderHealthInfo:
        """Check provider connectivity and availability."""

    @abstractmethod
    async def discover_instruments(
        self, request: InstrumentDiscoveryRequest
    ) -> InstrumentDiscoveryPage:
        """Discover instruments for a given exchange with optional pagination."""

    @abstractmethod
    async def get_instrument_metadata(
        self, request: InstrumentMetadataRequest
    ) -> DiscoveredInstrumentRecord | None:
        """Retrieve metadata for a single instrument if supported by the provider."""

