"""Supported exchange metadata registry (independent of data providers)."""

from dataclasses import dataclass

from app.market_data.domain.enums import AssetClass, Market


@dataclass(frozen=True)
class ExchangeMetadata:
    """Static reference metadata for a supported trading venue."""

    exchange_code: str
    exchange_name: str
    market: Market
    country: str
    timezone: str
    currency: str
    supported_asset_classes: tuple[AssetClass, ...]
    is_active: bool = True


_DEFAULT_EXCHANGES: tuple[ExchangeMetadata, ...] = (
    ExchangeMetadata(
        exchange_code="NSE",
        exchange_name="National Stock Exchange of India",
        market=Market.INDIA,
        country="IN",
        timezone="Asia/Kolkata",
        currency="INR",
        supported_asset_classes=(AssetClass.EQUITY, AssetClass.ETF, AssetClass.INDEX),
    ),
    ExchangeMetadata(
        exchange_code="BSE",
        exchange_name="Bombay Stock Exchange",
        market=Market.INDIA,
        country="IN",
        timezone="Asia/Kolkata",
        currency="INR",
        supported_asset_classes=(AssetClass.EQUITY, AssetClass.ETF, AssetClass.INDEX),
    ),
    ExchangeMetadata(
        exchange_code="NYSE",
        exchange_name="New York Stock Exchange",
        market=Market.UNITED_STATES,
        country="US",
        timezone="America/New_York",
        currency="USD",
        supported_asset_classes=(AssetClass.EQUITY, AssetClass.ETF, AssetClass.INDEX),
    ),
    ExchangeMetadata(
        exchange_code="NASDAQ",
        exchange_name="Nasdaq Stock Market",
        market=Market.UNITED_STATES,
        country="US",
        timezone="America/New_York",
        currency="USD",
        supported_asset_classes=(AssetClass.EQUITY, AssetClass.ETF, AssetClass.INDEX),
    ),
    ExchangeMetadata(
        exchange_code="BINANCE",
        exchange_name="Binance Spot & Derivatives",
        market=Market.CRYPTO,
        country="GLOBAL",
        timezone="UTC",
        currency="USDT",
        supported_asset_classes=(
            AssetClass.CRYPTO_SPOT,
            AssetClass.CRYPTO_PERPETUAL,
            AssetClass.CRYPTO_FUTURE,
        ),
    ),
    ExchangeMetadata(
        exchange_code="COINBASE",
        exchange_name="Coinbase Exchange",
        market=Market.CRYPTO,
        country="US",
        timezone="UTC",
        currency="USD",
        supported_asset_classes=(AssetClass.CRYPTO_SPOT,),
    ),
    ExchangeMetadata(
        exchange_code="KRAKEN",
        exchange_name="Kraken Digital Asset Exchange",
        market=Market.CRYPTO,
        country="US",
        timezone="UTC",
        currency="USD",
        supported_asset_classes=(
            AssetClass.CRYPTO_SPOT,
            AssetClass.CRYPTO_PERPETUAL,
            AssetClass.CRYPTO_FUTURE,
        ),
    ),
)


class ExchangeRegistry:
    """In-memory registry of supported exchanges and their market metadata."""

    def __init__(self, exchanges: tuple[ExchangeMetadata, ...] = _DEFAULT_EXCHANGES) -> None:
        self._exchanges: dict[str, ExchangeMetadata] = {
            ex.exchange_code: ex for ex in exchanges
        }

    def get(self, exchange_code: str) -> ExchangeMetadata | None:
        """Retrieve exchange metadata by normalized exchange_code."""
        return self._exchanges.get(exchange_code.strip().upper())

    def require(self, exchange_code: str) -> ExchangeMetadata:
        """Retrieve exchange metadata or raise ValueError if unsupported."""
        meta = self.get(exchange_code)
        if meta is None:
            raise ValueError(f"Unsupported exchange code: '{exchange_code}'.")
        return meta

    def list_all(self, market: Market | None = None) -> list[ExchangeMetadata]:
        """List all supported exchanges, optionally filtered by market."""
        items = list(self._exchanges.values())
        if market is not None:
            items = [ex for ex in items if ex.market == market]
        return sorted(items, key=lambda ex: ex.exchange_code)


_default_exchange_registry = ExchangeRegistry()


def get_exchange_registry() -> ExchangeRegistry:
    """Return the shared default ExchangeRegistry instance."""
    return _default_exchange_registry

