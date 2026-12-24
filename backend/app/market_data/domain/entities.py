"""Domain entities for exchanges, instruments, provider mappings, and discovery runs."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.market_data.domain.enums import (
    AssetClass,
    DiscoveryRunStatus,
    InstrumentStatus,
    Market,
)


class ExchangeDomain(BaseModel):
    """Domain representation of a trading venue / exchange."""

    exchange_code: str
    exchange_name: str
    market: Market
    country: str
    timezone: str
    currency: str
    is_active: bool = True


class InstrumentDomain(BaseModel):
    """Domain representation of a normalized exchange-listed instrument."""

    exchange_code: str
    market: Market
    asset_class: AssetClass
    symbol: str
    trading_symbol: str
    name: str | None = None
    isin: str | None = None
    exchange_instrument_id: str | None = None
    base_asset: str | None = None
    quote_asset: str | None = None
    currency: str
    lot_size: Decimal | None = None
    tick_size: Decimal | None = None
    contract_multiplier: Decimal | None = None
    expiry_date: date | None = None
    status: InstrumentStatus = InstrumentStatus.ACTIVE
    metadata: dict[str, Any] = Field(default_factory=dict)
    first_seen_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_seen_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProviderMappingDomain(BaseModel):
    """Links an internal instrument to a provider-specific identifier."""

    instrument_id: int
    provider_code: str
    provider_instrument_id: str
    provider_symbol: str
    provider_metadata: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class DiscoveryRunDomain(BaseModel):
    """Summary of an instrument discovery synchronization run."""

    provider_code: str
    exchange_code: str
    market: Market
    started_at: datetime
    completed_at: datetime | None = None
    status: DiscoveryRunStatus = DiscoveryRunStatus.RUNNING
    instruments_discovered: int = 0
    instruments_created: int = 0
    instruments_updated: int = 0
    instruments_rejected: int = 0
    error_summary: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

