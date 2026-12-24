"""Typed Pydantic schemas for Twelve Data REST/WebSocket payloads and entitlements."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class TwelveDataEntitlement(BaseModel):
    provider_code: str = "twelve_data"
    plan_name: str = "unknown"
    daily_credit_limit: int = 800
    per_minute_credit_limit: int = 8
    ws_entitled: bool | None = None
    coverage_limitations: str = (
        "Basic plan is subject to 800 daily API credits, per-minute credit caps, "
        "and plan-restricted endpoints/exchanges."
    )


class TwelveDataUsageState(BaseModel):
    credits_used_today: int = 0
    credits_used_current_minute: int = 0
    daily_limit: int = 800
    per_minute_limit: int = 8
    last_api_usage_sync_at: datetime | None = None
    plan_category: str = "unknown"


class TwelveDataBar(BaseModel):
    symbol: str
    exchange: str
    currency: str | None = None
    timeframe: str
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    feed: str = "twelve_data"
    entitlement_tier: str = "unknown"
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class TwelveDataQuote(BaseModel):
    symbol: str
    exchange: str | None = None
    currency: str | None = None
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    close: Decimal | None = None
    volume: Decimal | None = None
    source_timestamp: datetime | None = None
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
