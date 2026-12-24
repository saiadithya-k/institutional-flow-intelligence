"""Pydantic API schemas for macroeconomic series, observations, revisions, and sync runs."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class MacroSeriesResponse(BaseModel):
    """Stored macroeconomic series metadata."""

    model_config = ConfigDict(from_attributes=True)

    series_id: str
    title: str
    frequency: str
    frequency_short: str
    units: str
    units_short: str
    seasonal_adjustment: str
    seasonal_adjustment_short: str
    observation_start: date | None = None
    observation_end: date | None = None
    popularity: int | None = None
    provider_last_updated: datetime | None = None
    active: bool


class MacroObservationResponse(BaseModel):
    """Stored macroeconomic observation (missing values have value=None, is_missing=True)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    series_id: str
    observation_date: date
    value: Decimal | None = None
    is_missing: bool
    realtime_start: date
    realtime_end: date
    units: str
    frequency: str
    transformation: str
    provider_code: str
    ingestion_timestamp: datetime


class MacroObservationListResponse(BaseModel):
    """Paginated observations response."""

    items: list[MacroObservationResponse]
    total: int
    page: int
    page_size: int


class MacroRevisionResponse(BaseModel):
    """Audit record for a detected observation revision."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    series_id: str
    observation_date: date
    previous_value: Decimal | None = None
    new_value: Decimal | None = None
    previous_is_missing: bool
    new_is_missing: bool
    realtime_start: date
    realtime_end: date
    vintage_date: date | None = None
    detected_at: datetime


class MacroSyncRequest(BaseModel):
    """Request to synchronize one or more FRED series."""

    series_ids: list[str] | None = None
    start_date: date | None = None
    end_date: date | None = None
    incremental: bool = True


class MacroSyncRunResponse(BaseModel):
    """Macro synchronization run summary."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    provider_code: str
    series_id: str | None = None
    series_ids: list[str]
    start_date: date | None = None
    end_date: date | None = None
    status: str
    records_received: int
    records_inserted: int
    records_updated: int
    records_rejected: int
    started_at: datetime
    completed_at: datetime | None = None
    error_summary: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict, validation_alias="metadata_json")


class MacroSyncRunListResponse(BaseModel):
    """Paginated macro sync run list."""

    items: list[MacroSyncRunResponse]
    total: int
    page: int
    page_size: int

