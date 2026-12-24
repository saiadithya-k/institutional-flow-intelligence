"""Pydantic API schemas for FX reference-rate endpoints."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.market_data.providers.frankfurter.constants import FxSourceMode


class FxCurrencyResponse(BaseModel):
    """Persisted currency catalogue entry."""

    model_config = ConfigDict(from_attributes=True)

    currency_code: str
    currency_name: str
    symbol: str | None = None
    iso_numeric: int | None = None
    currency_type: str | None = None
    last_seen_at: datetime


class FxReferenceRateResponse(BaseModel):
    """Persisted daily FX reference rate."""

    model_config = ConfigDict(from_attributes=True)

    base_currency: str
    quote_currency: str
    rate_date: date
    rate: Decimal
    provider_code: str
    source_mode: FxSourceMode
    source_provider: str | None = None
    source_observation_date: date | None = None
    provider_metadata: dict[str, Any] = Field(default_factory=dict)
    ingestion_timestamp: datetime
    is_executable_quote: bool = False
    data_type: str = "DAILY_REFERENCE_RATE"


class FxRateHistoryResponse(BaseModel):
    """Paginated FX reference-rate history."""

    items: list[FxReferenceRateResponse]
    total: int
    page: int
    page_size: int


class FxSyncRequest(BaseModel):
    """Request to synchronize Frankfurter FX currencies and/or historical rates."""

    refresh_currencies: bool = True
    base_currency: str | None = Field(default=None, min_length=2, max_length=16)
    quote_currencies: list[str] | None = None
    from_date: date | None = None
    to_date: date | None = None
    source_provider: str | None = None
    expand_providers: bool = False


class FxSyncRunResponse(BaseModel):
    """FX synchronization run summary."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    provider_code: str
    source_mode: str
    source_provider: str | None = None
    base_currency: str
    quote_currencies: list[str]
    from_date: date
    to_date: date
    started_at: datetime
    completed_at: datetime | None = None
    status: str
    rates_fetched: int
    rates_inserted: int
    rates_updated: int
    rates_rejected: int
    error_summary: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict, validation_alias="metadata_json")


class FxSyncRunListResponse(BaseModel):
    """Paginated FX sync run history."""

    items: list[FxSyncRunResponse]
    total: int
    page: int
    page_size: int


class FxConvertRequest(BaseModel):
    """Request to convert an amount using stored daily reference rates."""

    amount: Decimal = Field(gt=0)
    from_currency: str = Field(min_length=2, max_length=16)
    to_currency: str = Field(min_length=2, max_length=16)
    as_of_date: date | None = None
    source_mode: FxSourceMode = FxSourceMode.FRANKFURTER_BLENDED
    allow_derived_inverse: bool = True

