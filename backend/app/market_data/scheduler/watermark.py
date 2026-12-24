"""Event-time watermark tracker & late/out-of-order/future event classifier."""

from datetime import datetime, timezone

from app.market_data.scheduler.enums import LateEventClassification, WindowState
from app.market_data.scheduler.schemas import ProcessingWindowRecord, SchedulerConfig


def _to_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class WatermarkTracker:
    """Tracks monotonic event-time watermarks per (provider, market, timeframe)."""

    def __init__(self, config: SchedulerConfig) -> None:
        self.config = config
        self._watermarks: dict[tuple[str, str, str], datetime] = {}

    def get_watermark(self, *, provider_code: str, market: str, timeframe: str) -> datetime | None:
        return self._watermarks.get((provider_code.upper(), market.upper(), timeframe.lower()))

    def advance(
        self,
        *,
        provider_code: str,
        market: str,
        timeframe: str,
        event_timestamp: datetime,
    ) -> datetime:
        ts = _to_utc(event_timestamp)
        key = (provider_code.upper(), market.upper(), timeframe.lower())
        prev = self._watermarks.get(key)
        if prev is None or ts > prev:
            self._watermarks[key] = ts
            return ts
        return prev

    def classify_event(
        self,
        *,
        event_timestamp: datetime | None,
        processing_timestamp: datetime,
        window: ProcessingWindowRecord,
    ) -> LateEventClassification:
        """Classify event lateness without ever substituting processing time for missing event time."""
        if event_timestamp is None:
            return LateEventClassification.FUTURE_REJECTED

        ev_ts = _to_utc(event_timestamp)
        proc_ts = _to_utc(processing_timestamp)

        # Future event check (> 60s ahead of processing clock)
        if (ev_ts - proc_ts).total_seconds() > 60.0:
            return LateEventClassification.FUTURE_REJECTED

        w_end = _to_utc(window.window_end)
        wm = self.get_watermark(
            provider_code=window.provider_code,
            market=window.market,
            timeframe=window.timeframe,
        )

        # If window is not yet finalized and event is before window_end or within allowed lateness
        lateness_past_end = (proc_ts - w_end).total_seconds()
        if window.state in (WindowState.OPEN, WindowState.CLOSING):
            if wm is None or ev_ts >= wm:
                return LateEventClassification.ON_TIME
            if (wm - ev_ts).total_seconds() <= self.config.allowed_lateness_seconds:
                return LateEventClassification.LATE_WITHIN_TOLERANCE
            return LateEventClassification.LATE_WITHIN_TOLERANCE

        # Window already CLOSED or FINALIZED
        if lateness_past_end <= self.config.allowed_lateness_seconds:
            return LateEventClassification.LATE_WITHIN_TOLERANCE
        if lateness_past_end <= self.config.allowed_lateness_seconds + self.config.rebuild_grace_seconds:
            return LateEventClassification.LATE_REQUIRES_REBUILD
        return LateEventClassification.TOO_LATE
