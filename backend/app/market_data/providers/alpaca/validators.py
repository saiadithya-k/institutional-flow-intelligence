"""Validation and parsing helpers for Alpaca Market Data v2 payloads."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from app.market_data.providers.alpaca.schemas import AlpacaBar, AlpacaQuote, AlpacaTrade


class AlpacaValidationError(ValueError):
    """Raised when Alpaca payload fails validation or feed entitlement rules."""


def assert_iex_feed(feed: str) -> str:
    cleaned = feed.strip().lower()
    if cleaned != "iex":
        raise AlpacaValidationError(
            f"Unsupported Alpaca feed '{feed}' on Basic plan. Only 'iex' is permitted; SIP requires paid entitlement."
        )
    return cleaned


def _to_dec(val: Any, field: str) -> Decimal:
    if val is None or val == "":
        raise AlpacaValidationError(f"Missing numeric field '{field}'.")
    try:
        d = Decimal(str(val))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise AlpacaValidationError(f"Invalid numeric '{field}': {val!r}") from exc
    if not d.is_finite():
        raise AlpacaValidationError(f"Non-finite '{field}': {val!r}")
    return d


def _parse_ts(raw: Any) -> datetime:
    if not raw:
        raise AlpacaValidationError("Missing timestamp.")
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise AlpacaValidationError(f"Invalid timestamp '{raw}': {exc}") from exc
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_alpaca_bar(
    raw: dict[str, Any], *, symbol: str, timeframe: str, feed: str = "iex"
) -> AlpacaBar:
    ts = _parse_ts(raw.get("t"))
    op = _to_dec(raw.get("o"), "o")
    hi = _to_dec(raw.get("h"), "h")
    lo = _to_dec(raw.get("l"), "l")
    cl = _to_dec(raw.get("c"), "c")
    vol = _to_dec(raw.get("v"), "v")
    if min(op, hi, lo, cl) <= 0:
        raise AlpacaValidationError("Bar OHLC prices must be positive.")
    if hi < max(op, cl, lo) or lo > min(op, cl, hi):
        raise AlpacaValidationError("Inconsistent bar OHLC relationships.")
    if vol < 0:
        raise AlpacaValidationError("Bar volume must be non-negative.")

    return AlpacaBar(
        symbol=symbol.strip().upper(),
        timeframe=timeframe,
        open_time=ts,
        open=op,
        high=hi,
        low=lo,
        close=cl,
        volume=vol,
        trade_count=int(raw["n"]) if raw.get("n") is not None else None,
        vwap=_to_dec(raw["vw"], "vw") if raw.get("vw") is not None else None,
        feed=assert_iex_feed(feed),
        raw_metadata=raw,
    )


def parse_alpaca_trade(raw: dict[str, Any], *, symbol: str, feed: str = "iex") -> AlpacaTrade:
    price = _to_dec(raw.get("p"), "p")
    size = _to_dec(raw.get("s"), "s")
    if price <= 0 or size <= 0:
        raise AlpacaValidationError("Trade price and size must be positive.")
    return AlpacaTrade(
        symbol=symbol.strip().upper(),
        exchange_trade_id=int(raw["i"]) if raw.get("i") is not None else None,
        price=price,
        size=size,
        exchange_timestamp=_parse_ts(raw.get("t")),
        exchange=raw.get("x"),
        feed=assert_iex_feed(feed),
        raw_metadata=raw,
    )


def parse_alpaca_quote(raw: dict[str, Any], *, symbol: str, feed: str = "iex") -> AlpacaQuote:
    bp = _to_dec(raw.get("bp"), "bp")
    bs = _to_dec(raw.get("bs"), "bs")
    ap = _to_dec(raw.get("ap"), "ap")
    as_ = _to_dec(raw.get("as"), "as")
    if bp <= 0 or ap <= 0 or bs < 0 or as_ < 0:
        raise AlpacaValidationError("Invalid bid/ask prices or sizes in Alpaca quote.")
    return AlpacaQuote(
        symbol=symbol.strip().upper(),
        bid_price=bp,
        bid_size=bs,
        ask_price=ap,
        ask_size=as_,
        source_timestamp=_parse_ts(raw.get("t")),
        feed=assert_iex_feed(feed),
        raw_metadata=raw,
    )
