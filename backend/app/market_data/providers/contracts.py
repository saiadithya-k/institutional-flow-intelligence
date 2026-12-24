"""Typed Pydantic request and response contracts for market data providers."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.market_data.domain.enums import AssetClass, InstrumentStatus, Market


class ProviderCapability(BaseModel):
    """Non-sensitive provider metadata and supported market/exchange capabilities."""

    provider_code: str = Field(min_length=1, max_length=64)
    provider_name: str = Field(min_length=1, max_length=128)
    version: str = Field(default="1.0.0")
    supported_markets: list[Market]
    supported_exchanges: list[str]
    supports_pagination: bool = True
    supports_incremental_discovery: bool = False
    is_enabled: bool = True


class ProviderHealthInfo(BaseModel):
    """Availability and health status reported by a provider adapter."""

    provider_code: str
    healthy: bool
    latency_ms: float | None = None
    message: str = "OK"
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DiscoveredInstrumentRecord(BaseModel):
    """Normalized-ready instrument record returned by a provider adapter."""

    provider_instrument_id: str = Field(min_length=1, max_length=128)
    provider_symbol: str = Field(min_length=1, max_length=128)
    exchange_code: str = Field(min_length=1, max_length=32)
    market: Market
    asset_class: AssetClass
    symbol: str = Field(min_length=1, max_length=64)
    trading_symbol: str = Field(min_length=1, max_length=64)
    name: str | None = None
    isin: str | None = None
    exchange_instrument_id: str | None = None
    base_asset: str | None = None
    quote_asset: str | None = None
    currency: str = Field(min_length=1, max_length=16)
    lot_size: Decimal | None = None
    tick_size: Decimal | None = None
    contract_multiplier: Decimal | None = None
    expiry_date: date | None = None
    status: InstrumentStatus = InstrumentStatus.ACTIVE
    provider_timestamp: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class InstrumentDiscoveryRequest(BaseModel):
    """Request parameters for provider instrument discovery."""

    exchange_code: str = Field(min_length=1, max_length=32)
    market: Market | None = None
    cursor: str | None = None
    page_size: int = Field(default=100, ge=1, le=5000)
    updated_since: datetime | None = None


class InstrumentDiscoveryPage(BaseModel):
    """Paginated discovery response from a provider adapter."""

    records: list[DiscoveredInstrumentRecord] = Field(default_factory=list)
    next_cursor: str | None = None
    has_more: bool = False
    total_available: int | None = None


class InstrumentMetadataRequest(BaseModel):
    """Request to fetch metadata for a single provider instrument."""

    exchange_code: str = Field(min_length=1, max_length=32)
    provider_instrument_id: str | None = None
    provider_symbol: str | None = None

