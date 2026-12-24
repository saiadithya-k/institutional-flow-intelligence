"""Strict validation and parsing helpers for Binance Spot market data."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from app.market_data.providers.binance.schemas import (
    BinanceBookTicker,
    BinanceKline,
    BinanceOrderBookLevel,
    BinanceOrderBookSnapshot,
    BinanceTrade,
)


class DataValidationError(ValueError):
    """Raised when incoming market data fails schema or consistency validation."""


def _to_decimal(value: Any, field_name: str) -> Decimal:
    if value is None or value == "":
        raise DataValidationError(f"Missing numeric field '{field_name}'.")
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise DataValidationError(
            f"Invalid numeric value for '{field_name}': {value!r}"
        ) from exc
    if not dec.is_finite():
        raise DataValidationError(f"Non-finite value for '{field_name}': {value!r}")
    return dec


def _ms_to_utc(ms_value: Any, field_name: str) -> datetime:
    if ms_value is None:
        raise DataValidationError(f"Missing timestamp field '{field_name}'.")
    try:
        ms = int(ms_value)
    except (ValueError, TypeError) as exc:
        raise DataValidationError(
            f"Invalid timestamp '{field_name}': {ms_value!r}"
        ) from exc
    if ms <= 0:
        raise DataValidationError(f"Non-positive timestamp '{field_name}': {ms}")
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)


def parse_and_validate_kline(
    raw: list[Any],
    *,
    symbol: str,
    timeframe: str,
    source_type: str = "HISTORICAL_REST",
) -> BinanceKline:
    """Validate and parse a 12-element Binance REST /api/v3/klines entry."""
    if not isinstance(raw, list) or len(raw) < 11:
        raise DataValidationError("Binance kline payload must have at least 11 elements.")

    open_time = _ms_to_utc(raw[0], "open_time")
    open_p = _to_decimal(raw[1], "open")
    high_p = _to_decimal(raw[2], "high")
    low_p = _to_decimal(raw[3], "low")
    close_p = _to_decimal(raw[4], "close")
    base_vol = _to_decimal(raw[5], "base_volume")
    close_time = _ms_to_utc(raw[6], "close_time")
    quote_vol = _to_decimal(raw[7], "quote_volume")
    trade_count = int(raw[8])
    taker_buy_base = _to_decimal(raw[9], "taker_buy_base_volume") if raw[9] is not None else None
    taker_buy_quote = _to_decimal(raw[10], "taker_buy_quote_volume") if raw[10] is not None else None

    if close_time < open_time:
        raise DataValidationError("Candle close_time cannot be earlier than open_time.")
    if min(open_p, high_p, low_p, close_p) <= 0:
        raise DataValidationError("Candle OHLC prices must be strictly positive.")
    if high_p < max(open_p, close_p, low_p):
        raise DataValidationError("Candle high is less than open/close/low.")
    if low_p > min(open_p, close_p, high_p):
        raise DataValidationError("Candle low is greater than open/close/high.")
    if base_vol < 0 or quote_vol < 0 or trade_count < 0:
        raise DataValidationError("Candle volumes and trade_count must be non-negative.")

    return BinanceKline(
        symbol=symbol.strip().upper(),
        timeframe=timeframe,
        open_time=open_time,
        close_time=close_time,
        open=open_p,
        high=high_p,
        low=low_p,
        close=close_p,
        base_volume=base_vol,
        quote_volume=quote_vol,
        trade_count=trade_count,
        taker_buy_base_volume=taker_buy_base,
        taker_buy_quote_volume=taker_buy_quote,
        source_type=source_type,
        raw_metadata={"raw_kline": raw},
    )


def parse_and_validate_raw_trade(
    raw: dict[str, Any],
    *,
    symbol: str,
    source_type: str = "HISTORICAL_REST",
) -> BinanceTrade:
    """Validate and parse a Binance /api/v3/trades record."""
    if "id" not in raw or "price" not in raw or "qty" not in raw or "time" not in raw:
        raise DataValidationError("Missing required fields in Binance raw trade.")
    trade_id = int(raw["id"])
    if trade_id < 0:
        raise DataValidationError(f"Negative trade ID: {trade_id}")
    price = _to_decimal(raw["price"], "price")
    qty = _to_decimal(raw["qty"], "qty")
    if price <= 0 or qty <= 0:
        raise DataValidationError("Trade price and quantity must be positive.")
    quote_qty = _to_decimal(raw["quoteQty"], "quoteQty") if raw.get("quoteQty") is not None else (price * qty)
    if quote_qty < 0:
        raise DataValidationError("Trade quote_quantity cannot be negative.")
    if "isBuyerMaker" not in raw:
        raise DataValidationError("Missing 'isBuyerMaker' in Binance raw trade.")

    return BinanceTrade(
        symbol=symbol.strip().upper(),
        trade_kind="RAW",
        exchange_trade_id=trade_id,
        trade_price=price,
        trade_quantity=qty,
        quote_quantity=quote_qty,
        exchange_timestamp=_ms_to_utc(raw["time"], "time"),
        is_buyer_maker=bool(raw["isBuyerMaker"]),
        source_type=source_type,
        raw_metadata=raw,
    )


def parse_and_validate_agg_trade(
    raw: dict[str, Any],
    *,
    symbol: str,
    source_type: str = "HISTORICAL_REST",
) -> BinanceTrade:
    """Validate and parse a Binance /api/v3/aggTrades record."""
    for key in ("a", "p", "q", "T", "m"):
        if key not in raw:
            raise DataValidationError(f"Missing '{key}' in Binance aggTrade.")
    agg_id = int(raw["a"])
    if agg_id < 0:
        raise DataValidationError(f"Negative aggTrade ID: {agg_id}")
    price = _to_decimal(raw["p"], "p")
    qty = _to_decimal(raw["q"], "q")
    if price <= 0 or qty <= 0:
        raise DataValidationError("aggTrade price and quantity must be positive.")

    return BinanceTrade(
        symbol=symbol.strip().upper(),
        trade_kind="AGGREGATE",
        exchange_trade_id=agg_id,
        trade_price=price,
        trade_quantity=qty,
        quote_quantity=price * qty,
        exchange_timestamp=_ms_to_utc(raw["T"], "T"),
        is_buyer_maker=bool(raw["m"]),
        source_type=source_type,
        raw_metadata=raw,
    )


def parse_book_ticker(raw: dict[str, Any]) -> BinanceBookTicker:
    """Validate and parse a /api/v3/ticker/bookTicker or @bookTicker payload."""
    symbol = raw.get("symbol") or raw.get("s")
    bid_p = raw.get("bidPrice") or raw.get("b")
    bid_q = raw.get("bidQty") or raw.get("B")
    ask_p = raw.get("askPrice") or raw.get("a")
    ask_q = raw.get("askQty") or raw.get("A")
    if not symbol:
        raise DataValidationError("Missing symbol in bookTicker.")
    bp = _to_decimal(bid_p, "bidPrice")
    bq = _to_decimal(bid_q, "bidQty")
    ap = _to_decimal(ask_p, "askPrice")
    aq = _to_decimal(ask_q, "askQty")
    if bp <= 0 or ap <= 0 or bq < 0 or aq < 0:
        raise DataValidationError("Invalid bid/ask prices or quantities in bookTicker.")
    event_time = _ms_to_utc(raw["E"], "E") if raw.get("E") else None
    return BinanceBookTicker(
        symbol=str(symbol).strip().upper(),
        bid_price=bp,
        bid_qty=bq,
        ask_price=ap,
        ask_qty=aq,
        event_time=event_time,
    )


def parse_order_book_snapshot(raw: dict[str, Any], symbol: str) -> BinanceOrderBookSnapshot:
    """Validate and parse a /api/v3/depth snapshot payload."""
    if "lastUpdateId" not in raw or "bids" not in raw or "asks" not in raw:
        raise DataValidationError("Missing required fields in depth snapshot.")
    bids = [
        BinanceOrderBookLevel(
            price=_to_decimal(lvl[0], "bid_price"),
            quantity=_to_decimal(lvl[1], "bid_qty"),
        )
        for lvl in raw["bids"]
    ]
    asks = [
        BinanceOrderBookLevel(
            price=_to_decimal(lvl[0], "ask_price"),
            quantity=_to_decimal(lvl[1], "ask_qty"),
        )
        for lvl in raw["asks"]
    ]
    return BinanceOrderBookSnapshot(
        symbol=symbol.strip().upper(),
        last_update_id=int(raw["lastUpdateId"]),
        bids=bids,
        asks=asks,
    )

