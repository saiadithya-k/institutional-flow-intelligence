"""Validation, secret redaction, timestamp normalization, and subscription budgeting for Upstox."""

from datetime import datetime, timezone
from decimal import Decimal
import re

from app.market_data.providers.upstox.constants import (
    IST_TIMEZONE,
    UPSTOX_FEED_MODES,
    UPSTOX_HOUR_INTERVAL_RANGE,
    UPSTOX_MAX_COMBINED_FULL_SUBSCRIPTIONS,
    UPSTOX_MAX_FULL_D30_SUBSCRIPTIONS,
    UPSTOX_MAX_FULL_SUBSCRIPTIONS,
    UPSTOX_MAX_LTPC_SUBSCRIPTIONS,
    UPSTOX_MINUTE_INTERVAL_RANGE,
)
from app.market_data.providers.upstox.schemas import UpstoxCandle

_BEARER_PATTERN = re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.IGNORECASE)


def redact_upstox_secrets(text: str, token: str | None = None) -> str:
    """Scrub any Analytics Token or Bearer secret from logs and error messages."""
    cleaned = _BEARER_PATTERN.sub("Bearer [REDACTED]", text)
    if token and len(token) >= 6:
        cleaned = cleaned.replace(token, "[REDACTED_TOKEN]")
    return cleaned


def normalize_upstox_timestamp(raw_ts: str | int | float) -> tuple[datetime, str]:
    """Convert an ISO timestamp or epoch milliseconds to (UTC datetime, IST ISO string)."""
    if isinstance(raw_ts, (int, float)):
        # Upstox V3 feed timestamps are epoch milliseconds
        sec = float(raw_ts) / 1000.0 if raw_ts > 1e11 else float(raw_ts)
        dt_utc = datetime.fromtimestamp(sec, tz=timezone.utc)
    else:
        parsed = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=IST_TIMEZONE)
        dt_utc = parsed.astimezone(timezone.utc)
    dt_ist = dt_utc.astimezone(IST_TIMEZONE).isoformat()
    return dt_utc, dt_ist


def validate_upstox_candle(candle: UpstoxCandle) -> None:
    """Validate OHLCV consistency for Upstox candles (fail on fabricated/corrupt bars)."""
    if candle.high < candle.low:
        raise ValueError(f"Invalid candle for {candle.instrument_key}: high < low.")
    if candle.open <= Decimal("0") or candle.close <= Decimal("0"):
        raise ValueError(f"Invalid candle for {candle.instrument_key}: non-positive price.")
    if candle.high < max(candle.open, candle.close) or candle.low > min(candle.open, candle.close):
        raise ValueError(f"Invalid candle for {candle.instrument_key}: OHLC bounds inconsistent.")
    if candle.volume < 0:
        raise ValueError(f"Invalid candle for {candle.instrument_key}: negative volume.")


def validate_historical_interval(unit: str, interval: int) -> None:
    """Validate Historical/Intraday Candle V3 unit & interval bounds."""
    if unit == "minutes":
        lo, hi = UPSTOX_MINUTE_INTERVAL_RANGE
        if not (lo <= interval <= hi):
            raise ValueError(f"Minute interval must be between {lo} and {hi}, got {interval}.")
    elif unit == "hours":
        lo, hi = UPSTOX_HOUR_INTERVAL_RANGE
        if not (lo <= interval <= hi):
            raise ValueError(f"Hour interval must be between {lo} and {hi}, got {interval}.")
    elif unit in ("days", "weeks", "months"):
        if interval != 1:
            raise ValueError(f"Interval for '{unit}' must be 1, got {interval}.")
    else:
        raise ValueError(f"Unsupported historical interval unit: '{unit}'.")


def validate_subscription_budget(
    *,
    mode: str,
    requested_keys: list[str],
    existing_counts: dict[str, int] | None = None,
) -> None:
    """Enforce official Upstox normal-tier WebSocket subscription limits."""
    if mode not in UPSTOX_FEED_MODES:
        raise ValueError(f"Unsupported Upstox V3 feed mode '{mode}'. Allowed: {UPSTOX_FEED_MODES}")
    counts = dict(existing_counts or {})
    new_total = counts.get(mode, 0) + len(requested_keys)
    if mode == "ltpc" and new_total > UPSTOX_MAX_LTPC_SUBSCRIPTIONS:
        raise ValueError(
            f"LTPC subscription limit ({UPSTOX_MAX_LTPC_SUBSCRIPTIONS}) exceeded: {new_total}."
        )
    if mode == "full" and new_total > UPSTOX_MAX_FULL_SUBSCRIPTIONS:
        raise ValueError(
            f"Full-mode subscription limit ({UPSTOX_MAX_FULL_SUBSCRIPTIONS}) exceeded: {new_total}."
        )
    if mode == "full_d30" and new_total > UPSTOX_MAX_FULL_D30_SUBSCRIPTIONS:
        raise ValueError(
            f"Full-D30 subscription limit ({UPSTOX_MAX_FULL_D30_SUBSCRIPTIONS}) exceeded: {new_total}."
        )
    combined_full = (
        (new_total if mode in ("full", "full_d30", "option_greeks") else 0)
        + sum(
            v
            for k, v in counts.items()
            if k in ("full", "full_d30", "option_greeks") and k != mode
        )
    )
    if mode in ("full", "full_d30", "option_greeks") and combined_full > UPSTOX_MAX_COMBINED_FULL_SUBSCRIPTIONS:
        raise ValueError(
            f"Combined Full/Greeks subscription limit ({UPSTOX_MAX_COMBINED_FULL_SUBSCRIPTIONS}) exceeded: {combined_full}."
        )
