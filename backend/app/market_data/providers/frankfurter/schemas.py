"""Typed Pydantic schemas for Frankfurter v2 API payloads."""

from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.market_data.providers.frankfurter.constants import FxSourceMode


class FrankfurterCurrencyItem(BaseModel):
    """Currency entry returned by GET /v2/currencies."""

    iso_code: str
    name: str
    symbol: str | None = None
    iso_numeric: int | None = None
    currency_type: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class FrankfurterProviderItem(BaseModel):
    """Source provider metadata returned by GET /v2/providers."""

    key: str
    name: str
    country_code: str | None = None
    rate_type: str | None = None
    pivot_currency: str | None = None
    data_url: str | None = None
    terms_url: str | None = None
    start_date: date | None = None
    end_date: date | None = None


class ContributingProviderRate(BaseModel):
    """Provider attribution entry when expand=providers is requested."""

    key: str
    observation_date: date | None = None
    rate: Decimal
    excluded: bool = False


class FrankfurterRateObservation(BaseModel):
    """Validated daily FX reference-rate observation."""

    base_currency: str
    quote_currency: str
    rate_date: date
    rate: Decimal
    source_mode: FxSourceMode
    source_provider: str | None = None
    source_observation_date: date | None = None
    contributing_providers: list[ContributingProviderRate] = Field(default_factory=list)
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class FrankfurterCoverage(BaseModel):
    """Coverage bounds returned by GET /v2/coverage."""

    base: str
    quotes: list[str] | None = None
    providers: list[str] | None = None
    start_date: date
    end_date: date

