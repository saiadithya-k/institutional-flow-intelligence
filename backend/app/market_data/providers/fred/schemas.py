"""Typed Pydantic schemas for FRED API v1 responses."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class FredSeriesMetadata(BaseModel):
    """Metadata returned by /fred/series or /fred/series/search."""

    series_id: str
    title: str
    observation_start: date | None = None
    observation_end: date | None = None
    frequency: str
    frequency_short: str
    units: str
    units_short: str
    seasonal_adjustment: str
    seasonal_adjustment_short: str
    popularity: int | None = None
    last_updated: datetime | None = None
    notes: str | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class FredObservationItem(BaseModel):
    """Single observation returned by /fred/series/observations."""

    series_id: str
    observation_date: date
    value: Decimal | None = None
    is_missing: bool = False
    realtime_start: date
    realtime_end: date
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class FredObservationsPage(BaseModel):
    """Paginated response from /fred/series/observations."""

    series_id: str
    realtime_start: date
    realtime_end: date
    units: str
    output_type: int
    count: int
    offset: int
    limit: int
    observations: list[FredObservationItem] = Field(default_factory=list)


class FredReleaseItem(BaseModel):
    """Release metadata returned by /fred/releases."""

    id: int
    name: str
    press_release: bool | None = None
    link: str | None = None
    realtime_start: date | None = None
    realtime_end: date | None = None


class FredSourceItem(BaseModel):
    """Source metadata returned by /fred/sources."""

    id: int
    name: str
    link: str | None = None


class FredTagItem(BaseModel):
    """Tag metadata returned by /fred/tags."""

    name: str
    group_id: str | None = None
    popularity: int | None = None
    series_count: int | None = None

