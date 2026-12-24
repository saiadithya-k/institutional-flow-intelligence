"""Domain, identifier, and exchange registry tests for M2.1."""

import pytest
from pydantic import ValidationError

from app.market_data.domain.enums import AssetClass, InstrumentStatus, Market
from app.market_data.domain.identifiers import (
    ExchangeAwareIdentifier,
    normalize_optional_isin,
    normalize_symbol,
)
from app.market_data.exchanges.registry import ExchangeRegistry


def test_market_and_asset_class_enums() -> None:
    """Required markets, asset classes, and statuses exist."""
    assert {m.value for m in Market} == {"INDIA", "UNITED_STATES", "CRYPTO"}
    assert {a.value for a in AssetClass} == {
        "EQUITY",
        "ETF",
        "INDEX",
        "CRYPTO_SPOT",
        "CRYPTO_PERPETUAL",
        "CRYPTO_FUTURE",
    }
    assert {s.value for s in InstrumentStatus} == {
        "ACTIVE",
        "INACTIVE",
        "DELISTED",
        "SUSPENDED",
        "UNKNOWN",
    }


def test_symbol_and_isin_normalization() -> None:
    """Symbols and ISINs normalize cleanly while rejecting invalid formats."""
    assert normalize_symbol("  infy  ") == "INFY"
    assert normalize_symbol("btc usdt") == "BTCUSDT"
    assert normalize_optional_isin(" ine009a01021 ") == "INE009A01021"
    assert normalize_optional_isin("   ") is None

    with pytest.raises(ValueError):
        normalize_symbol("   ")

    with pytest.raises(ValueError):
        normalize_optional_isin("BAD_ISIN")


def test_exchange_aware_identity_and_crypto_validation() -> None:
    """Same symbol on different exchanges has distinct exchange-aware identity."""
    india_id = ExchangeAwareIdentifier(
        exchange_code="nse",
        market=Market.INDIA,
        asset_class=AssetClass.EQUITY,
        symbol="RELIANCE",
        trading_symbol="RELIANCE-EQ",
        isin="INE002A01018",
    )
    us_id = ExchangeAwareIdentifier(
        exchange_code="nasdaq",
        market=Market.UNITED_STATES,
        asset_class=AssetClass.EQUITY,
        symbol="RELIANCE",
        trading_symbol="RELIANCE",
    )
    assert india_id.exchange_code == "NSE"
    assert us_id.exchange_code == "NASDAQ"
    assert (india_id.exchange_code, india_id.symbol) != (
        us_id.exchange_code,
        us_id.symbol,
    )

    crypto_id = ExchangeAwareIdentifier(
        exchange_code="binance",
        market=Market.CRYPTO,
        asset_class=AssetClass.CRYPTO_SPOT,
        symbol="BTCUSDT",
        trading_symbol="BTC/USDT",
        base_asset="btc",
        quote_asset="usdt",
    )
    assert crypto_id.base_asset == "BTC"
    assert crypto_id.quote_asset == "USDT"

    with pytest.raises(ValidationError):
        ExchangeAwareIdentifier(
            exchange_code="BINANCE",
            market=Market.CRYPTO,
            asset_class=AssetClass.CRYPTO_SPOT,
            symbol="BTCUSDT",
            trading_symbol="BTC/USDT",
        )


def test_exchange_registry_supports_required_venues() -> None:
    """ExchangeRegistry provides NSE, NYSE, NASDAQ, and crypto venues."""
    registry = ExchangeRegistry()
    assert registry.require("NSE").market == Market.INDIA
    assert registry.require("NYSE").market == Market.UNITED_STATES
    assert registry.require("NASDAQ").market == Market.UNITED_STATES
    assert registry.require("BINANCE").market == Market.CRYPTO

    with pytest.raises(ValueError):
        registry.require("UNKNOWN_EXCHANGE")

