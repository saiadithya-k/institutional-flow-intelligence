"""Provider registry managing registered MarketDataProvider adapters."""

from app.core.exceptions import IFIException
from app.market_data.providers.base import MarketDataProvider
from app.market_data.providers.contracts import ProviderCapability


class ProviderNotFoundError(IFIException):
    """Raised when a requested provider_code is not registered."""

    def __init__(self, provider_code: str) -> None:
        super().__init__(
            message=f"Market data provider '{provider_code}' is not registered.",
            status_code=404,
            error_code="provider_not_found",
            details={"provider_code": provider_code},
        )


class ProviderUnavailableError(IFIException):
    """Raised when a registered provider is disabled or incompatible."""

    def __init__(self, message: str, details: dict | None = None) -> None:
        super().__init__(
            message=message,
            status_code=400,
            error_code="provider_unavailable",
            details=details,
        )


class ProviderRegistry:
    """Central registry for market data provider adapters."""

    def __init__(self) -> None:
        self._providers: dict[str, MarketDataProvider] = {}

    def register(self, provider: MarketDataProvider) -> None:
        """Register a provider by unique lowercase provider_code."""
        code = provider.provider_code.strip().lower()
        if not code:
            raise ValueError("provider_code must not be empty.")
        if code in self._providers:
            raise ValueError(f"Provider '{code}' is already registered.")
        self._providers[code] = provider

    def unregister(self, provider_code: str) -> MarketDataProvider | None:
        """Remove a provider by code if registered."""
        return self._providers.pop(provider_code.strip().lower(), None)

    def get(self, provider_code: str) -> MarketDataProvider | None:
        """Return a registered provider or None."""
        return self._providers.get(provider_code.strip().lower())

    def require(self, provider_code: str) -> MarketDataProvider:
        """Return a registered provider or raise ProviderNotFoundError."""
        provider = self.get(provider_code)
        if provider is None:
            raise ProviderNotFoundError(provider_code.strip().lower())
        return provider

    def list_capabilities(self) -> list[ProviderCapability]:
        """Return non-sensitive capabilities for all registered providers."""
        return [
            self._providers[code].capabilities()
            for code in sorted(self._providers.keys())
        ]

    def supports_exchange(self, provider_code: str, exchange_code: str) -> bool:
        """Check whether a registered provider supports a given exchange."""
        provider = self.require(provider_code)
        caps = provider.capabilities()
        supported = {ex.strip().upper() for ex in caps.supported_exchanges}
        return exchange_code.strip().upper() in supported


_default_provider_registry = ProviderRegistry()


def get_provider_registry() -> ProviderRegistry:
    """Return the shared default ProviderRegistry instance."""
    return _default_provider_registry

