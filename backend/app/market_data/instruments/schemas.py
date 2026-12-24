"""Pydantic schemas for Instrument Master and Discovery API endpoints."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.market_data.domain.enums import (
    AssetClass,
    DiscoveryRunStatus,
    InstrumentStatus,
    Market,
)


class ExchangeResponse(BaseModel):
    """Exchange metadata returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    exchange_code: str
    exchange_name: str
    market: Market
    country: str
    timezone: str
    currency: str
    supported_asset_classes: list[AssetClass] = Field(default_factory=list)
    is_active: bool = True


class MarketInfoResponse(BaseModel):
    """Supported market and its allowed asset classes."""

    market: Market
    asset_classes: list[AssetClass]
    exchanges: list[str]


class ProviderMappingResponse(BaseModel):
    """Provider mapping summary attached to an instrument."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    provider_code: str
    provider_instrument_id: str
    provider_symbol: str
    is_active: bool
    updated_at: datetime


class InstrumentResponse(BaseModel):
    """Detailed instrument response including exchange metadata."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    exchange_id: int
    exchange: ExchangeResponse | None = None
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
    status: InstrumentStatus
    metadata: dict[str, Any] = Field(default_factory=dict, validation_alias="metadata_json")
    first_seen_at: datetime
    last_seen_at: datetime
    created_at: datetime
    updated_at: datetime


class InstrumentListResponse(BaseModel):
    """Paginated instrument list response."""

    items: list[InstrumentResponse]
    total: int
    page: int
    page_size: int


class DiscoveryRunCreateRequest(BaseModel):
    """Request payload to initiate an instrument discovery run."""

    provider_code: str = Field(min_length=1, max_length=64)
    exchange_code: str = Field(min_length=1, max_length=32)
    page_size: int | None = Field(default=None, ge=1, le=5000)


class DiscoveryRunResponse(BaseModel):
    """Discovery run statistics and status response."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    provider_code: str
    exchange_code: str
    market: Market
    started_at: datetime
    completed_at: datetime | None = None
    status: DiscoveryRunStatus
    instruments_discovered: int
    instruments_created: int
    instruments_updated: int
    instruments_rejected: int
    error_summary: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict, validation_alias="metadata_json")


class DiscoveryRunListResponse(BaseModel):
    """Paginated discovery run list response."""

    items: list[DiscoveryRunResponse]
    total: int
    page: int
    page_size: int

