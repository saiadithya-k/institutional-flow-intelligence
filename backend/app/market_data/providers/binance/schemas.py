"""Typed Pydantic schemas for Binance Spot REST/WebSocket payloads and responses."""

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class BinanceDiscoveryFilterMode(str, Enum):
    """Configurable symbol filtering mode for Binance Spot discovery."""

    ALLOWLIST = "allowlist"
    QUOTE_ASSETS = "quote_assets"
    ALL_ELIGIBLE = "all_eligible"


class BinanceRateLimitState(BaseModel):
    """Observed Binance API rate-limit telemetry from response headers."""

    used_weight_1m: int | None = None
    retry_after_seconds: int | None = None
    last_rate_limited_at: datetime | None = None
    total_rate_limit_hits: int = 0


class BinanceKline(BaseModel):
    """Validated OHLCV candle parsed from Binance kline payload."""

    symbol: str
    timeframe: str
    open_time: datetime
    close_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    base_volume: Decimal
    quote_volume: Decimal
    trade_count: int
    taker_buy_base_volume: Decimal | None = None
    taker_buy_quote_volume: Decimal | None = None
    source_type: str = "HISTORICAL_REST"
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class BinanceTrade(BaseModel):
    """Validated raw or aggregate trade parsed from Binance payload."""

    symbol: str
    trade_kind: str  # "RAW" or "AGGREGATE"
    exchange_trade_id: int
    trade_price: Decimal
    trade_quantity: Decimal
    quote_quantity: Decimal | None = None
    exchange_timestamp: datetime
    is_buyer_maker: bool
    source_type: str = "HISTORICAL_REST"
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class BinanceBookTicker(BaseModel):
    """Best bid/ask snapshot from /api/v3/ticker/bookTicker or @bookTicker."""

    symbol: str
    bid_price: Decimal
    bid_qty: Decimal
    ask_price: Decimal
    ask_qty: Decimal
    event_time: datetime | None = None
    received_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BinanceOrderBookLevel(BaseModel):
    """Single price/quantity level in an order-book snapshot."""

    price: Decimal
    quantity: Decimal


class BinanceOrderBookSnapshot(BaseModel):
    """REST order-book depth snapshot from /api/v3/depth."""

    symbol: str
    last_update_id: int
    bids: list[BinanceOrderBookLevel]
    asks: list[BinanceOrderBookLevel]
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    is_synchronized_stream: bool = False
    note: str = (
        "REST depth snapshot only; full WebSocket diff-stream sequence synchronization "
        "is not enabled in M2.2.1."
    )


class BinanceSymbolSummary(BaseModel):
    """Parsed Spot symbol metadata from /api/v3/exchangeInfo."""

    symbol: str
    status: str
    base_asset: str
    quote_asset: str
    is_spot_trading_allowed: bool
    tick_size: Decimal | None = None
    step_size: Decimal | None = None
    min_qty: Decimal | None = None
    permissions: list[str] = Field(default_factory=list)

