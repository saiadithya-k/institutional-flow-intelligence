"""Deterministic UTC and exchange-session time-window boundary calculations."""

from datetime import datetime, timedelta, timezone

from app.market_data.flow.enums import FlowTimeframe
from app.market_data.providers.upstox.constants import IST_TIMEZONE

TIMEFRAME_SECONDS: dict[str, int] = {
    FlowTimeframe.M1.value: 60,
    FlowTimeframe.M5.value: 300,
    FlowTimeframe.M15.value: 900,
    FlowTimeframe.H1.value: 3600,
    FlowTimeframe.H4.value: 14400,
    FlowTimeframe.D1.value: 86400,
}


def compute_window_bounds(
    timestamp_utc: datetime,
    timeframe: str,
    *,
    market: str = "UNITED_STATES",
) -> tuple[datetime, datetime]:
    """Return non-overlapping (window_start_utc, window_end_utc) for the given timeframe."""
    tf = timeframe.strip().lower()
    if tf not in TIMEFRAME_SECONDS:
        raise ValueError(f"Unsupported aggregation timeframe '{timeframe}'.")

    ts = (
        timestamp_utc.replace(tzinfo=timezone.utc)
        if timestamp_utc.tzinfo is None
        else timestamp_utc.astimezone(timezone.utc)
    )

    if tf == FlowTimeframe.D1.value and market.strip().upper() == "INDIA":
        # Align Indian daily session boundary to Asia/Kolkata trading date, persisted in UTC
        ts_ist = ts.astimezone(IST_TIMEZONE)
        start_ist = ts_ist.replace(hour=0, minute=0, second=0, microsecond=0)
        end_ist = start_ist + timedelta(days=1)
        return start_ist.astimezone(timezone.utc), end_ist.astimezone(timezone.utc)

    step = TIMEFRAME_SECONDS[tf]
    epoch_sec = int(ts.timestamp())
    start_sec = (epoch_sec // step) * step
    start_utc = datetime.fromtimestamp(start_sec, tz=timezone.utc)
    return start_utc, start_utc + timedelta(seconds=step)
