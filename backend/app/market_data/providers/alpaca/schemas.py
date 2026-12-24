"""Typed Pydantic schemas for Alpaca Market Data REST/WebSocket payloads."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class AlpacaEntitlement(BaseModel):
    provider_code: str = "alpaca"
    plan_tier: str = "basic_iex"
    permitted_feed: str = "iex"
    sip_entitled: bool = False
    max_ws_symbols: int = 30
    max_historical_rpm: int = 200
    historical_delay_minutes: int = 15
    coverage_limitations: str = (
        "Basic plan uses IEX feed only (not consolidated SIP), caps WebSocket "
        "subscriptions at 30 symbols, and restricts latest 15-minute historical data."
    )


class AlpacaUsageState(BaseModel):
    requests_last_minute: int = 0
    max_requests_per_minute: int = 200
    total_requests: int = 0
    rate_limit_hits: int = 0


class AlpacaBar(BaseModel):
    symbol: str
    timeframe: str
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    trade_count: int | None = None
    vwap: Decimal | None = None
    feed: str = "iex"
    entitlement_tier: str = "basic_iex"
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class AlpacaTrade(BaseModel):
    symbol: str
    exchange_trade_id: int | None = None
    price: Decimal
    size: Decimal
    exchange_timestamp: datetime
    exchange: str | None = None
    feed: str = "iex"
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class AlpacaQuote(BaseModel):
    symbol: str
    bid_price: Decimal
    bid_size: Decimal
    ask_price: Decimal
    ask_size: Decimal
    source_timestamp: datetime
    feed: str = "iex"
    entitlement_tier: str = "basic_iex"
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
