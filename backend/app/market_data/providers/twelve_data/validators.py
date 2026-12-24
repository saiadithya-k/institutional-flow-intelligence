"""Validation and parsing helpers for Twelve Data REST & WebSocket payloads."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from app.market_data.providers.twelve_data.schemas import TwelveDataBar, TwelveDataQuote


class TwelveDataValidationError(ValueError):
    """Raised when Twelve Data payload fails validation."""


def _to_dec(val: Any, field: str) -> Decimal:
    if val is None or val == "":
        raise TwelveDataValidationError(f"Missing numeric field '{field}'.")
    try:
        d = Decimal(str(val))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise TwelveDataValidationError(f"Invalid numeric '{field}': {val!r}") from exc
    if not d.is_finite():
        raise TwelveDataValidationError(f"Non-finite '{field}': {val!r}")
    return d


def _parse_dt(raw: Any) -> datetime:
    if not raw:
        raise TwelveDataValidationError("Missing datetime.")
    text = str(raw).strip().replace(" ", "T")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise TwelveDataValidationError(f"Invalid datetime '{raw}': {exc}") from exc
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_twelve_data_bar(
    raw: dict[str, Any],
    *,
    symbol: str,
    exchange: str,
    currency: str | None,
    timeframe: str,
    entitlement_tier: str = "unknown",
) -> TwelveDataBar:
    """Validate and parse a Twelve Data /time_series value object."""
    dt = _parse_dt(raw.get("datetime"))
    op = _to_dec(raw.get("open"), "open")
    hi = _to_dec(raw.get("high"), "high")
    lo = _to_dec(raw.get("low"), "low")
    cl = _to_dec(raw.get("close"), "close")
    vol = _to_dec(raw.get("volume", "0"), "volume") if raw.get("volume") is not None else Decimal("0")

    if min(op, hi, lo, cl) <= 0:
        raise TwelveDataValidationError("OHLC prices must be strictly positive.")
    if hi < max(op, cl, lo) or lo > min(op, cl, hi):
        raise TwelveDataValidationError("Inconsistent OHLC relationships.")
    if vol < 0:
        raise TwelveDataValidationError("Volume must be non-negative.")

    return TwelveDataBar(
        symbol=symbol.strip().upper(),
        exchange=exchange.strip().upper(),
        currency=currency.strip().upper() if currency else None,
        timeframe=timeframe,
        open_time=dt,
        open=op,
        high=hi,
        low=lo,
        close=cl,
        volume=vol,
        entitlement_tier=entitlement_tier,
        raw_metadata=raw,
    )


def parse_twelve_data_quote(raw: dict[str, Any]) -> TwelveDataQuote:
    """Validate and parse a Twelve Data /quote response."""
    sym = str(raw.get("symbol") or "").strip().upper()
    if not sym:
        raise TwelveDataValidationError("Missing symbol in Twelve Data quote.")
    ts = (
        datetime.fromtimestamp(int(raw["timestamp"]), tz=timezone.utc)
        if raw.get("timestamp")
        else None
    )
    return TwelveDataQuote(
        symbol=sym,
        exchange=str(raw["exchange"]).upper() if raw.get("exchange") else None,
        currency=str(raw["currency"]).upper() if raw.get("currency") else None,
        open=_to_dec(raw["open"], "open") if raw.get("open") else None,
        high=_to_dec(raw["high"], "high") if raw.get("high") else None,
        low=_to_dec(raw["low"], "low") if raw.get("low") else None,
        close=_to_dec(raw["close"], "close") if raw.get("close") else None,
        volume=_to_dec(raw["volume"], "volume") if raw.get("volume") else None,
        source_timestamp=ts,
        raw_metadata=raw,
    )
