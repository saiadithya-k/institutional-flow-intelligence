"""Pydantic schemas for Upstox personal research market data."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.entitlements.enums import DataAccessScope, DataClassification


class UpstoxAuthValidationResult(BaseModel):
    """Sanitized result of validating an Upstox Analytics Token (never exposes token)."""

    valid: bool
    user_id: str | None = None
    user_name: str | None = None
    exchanges: list[str] = Field(default_factory=list)
    is_active: bool = False
    read_only: bool = True
    error_code: str | None = None
    message: str


class UpstoxCandle(BaseModel):
    """Normalized Historical/Intraday V3 candle with UTC + IST provenance."""

    provider_code: str = "UPSTOX"
    instrument_key: str
    interval: str
    open_time_utc: datetime
    exchange_timestamp_ist: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int = Field(ge=0)
    open_interest: int = Field(default=0, ge=0)
    received_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data_classification: DataClassification = DataClassification.PERSONAL_RESTRICTED
    access_scope: DataAccessScope = DataAccessScope.PERSONAL
    entitlement_reference: str | None = None


class UpstoxDepthLevel(BaseModel):
    """Single bid/ask quote level from Market Feed V3 (Full / Full D30 / FirstLevel)."""

    bid_price: Decimal
    bid_quantity: int = Field(ge=0)
    ask_price: Decimal
    ask_quantity: int = Field(ge=0)


class UpstoxOptionGreeks(BaseModel):
    """Option Greeks decoded from Upstox Market Feed V3."""

    delta: Decimal | None = None
    theta: Decimal | None = None
    gamma: Decimal | None = None
    vega: Decimal | None = None
    rho: Decimal | None = None


class UpstoxFeedTick(BaseModel):
    """Normalized Market Feed V3 message for a single instrument."""

    provider_code: str = "UPSTOX"
    instrument_key: str
    feed_mode: Literal["ltpc", "option_greeks", "full", "full_d30", "unknown"] = "unknown"
    ltp: Decimal | None = None
    ltt_utc: datetime | None = None
    ltq: int | None = None
    close_price: Decimal | None = None
    atp: Decimal | None = None
    volume_traded_today: int | None = None
    open_interest: Decimal | None = None
    implied_volatility: Decimal | None = None
    total_buy_quantity: Decimal | None = None
    total_sell_quantity: Decimal | None = None
    depth: list[UpstoxDepthLevel] = Field(default_factory=list)
    option_greeks: UpstoxOptionGreeks | None = None
    source_timestamp_utc: datetime
    exchange_timestamp_ist: str
    received_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data_classification: DataClassification = DataClassification.PERSONAL_RESTRICTED
    access_scope: DataAccessScope = DataAccessScope.PERSONAL
    entitlement_reference: str | None = None


class UpstoxFeedMessage(BaseModel):
    """Top-level decoded V3 FeedResponse envelope."""

    message_type: str
    current_ts_utc: datetime
    ticks: list[UpstoxFeedTick] = Field(default_factory=list)
    market_status: dict[str, str] = Field(default_factory=dict)
