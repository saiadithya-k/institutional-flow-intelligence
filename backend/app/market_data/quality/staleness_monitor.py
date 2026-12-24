"""Stale-feed, heartbeat, and missing-update monitor distinguishing market close and low activity."""

from collections import OrderedDict
from datetime import datetime, timezone

from app.market_data.quality.enums import MarketSessionState, QualityReasonCode
from app.market_data.quality.schemas import InstrumentStalenessState


class StalenessMonitor:
    """Tracks per-instrument and provider connection freshness without fabricating ticks."""

    def __init__(
        self,
        *,
        max_instruments: int = 10_000,
        default_stale_seconds: float = 30.0,
        low_activity_stale_seconds: float = 300.0,
        heartbeat_timeout_seconds: float = 30.0,
    ) -> None:
        self.max_instruments = max_instruments
        self.default_stale_seconds = default_stale_seconds
        self.low_activity_stale_seconds = low_activity_stale_seconds
        self.heartbeat_timeout_seconds = heartbeat_timeout_seconds
        self._instruments: OrderedDict[str, InstrumentStalenessState] = OrderedDict()
        self.ws_connected: bool = True
        self.last_heartbeat_at: datetime | None = None
        self.last_connected_at: datetime | None = None
        self.last_reconnected_at: datetime | None = None
        self.feed_interruptions: int = 0

    def record_connection(self, *, reconnected: bool = False, now: datetime | None = None) -> None:
        ts = now or datetime.now(timezone.utc)
        self.ws_connected = True
        self.last_connected_at = ts
        self.last_heartbeat_at = ts
        if reconnected:
            self.last_reconnected_at = ts

    def record_disconnection(self) -> None:
        if self.ws_connected:
            self.feed_interruptions += 1
        self.ws_connected = False

    def record_heartbeat(self, now: datetime | None = None) -> None:
        self.last_heartbeat_at = now or datetime.now(timezone.utc)

    def record_observation(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        feed_mode: str,
        is_quote: bool,
        has_depth: bool,
        is_low_activity: bool = False,
        received_at: datetime | None = None,
    ) -> None:
        ts = received_at or datetime.now(timezone.utc)
        key = f"{provider_code}|{instrument_key}"
        state = self._instruments.get(key)
        if state is None:
            state = InstrumentStalenessState(
                provider_code=provider_code,
                provider_instrument_key=instrument_key,
                feed_mode=feed_mode,
                is_low_activity=is_low_activity,
            )
            self._instruments[key] = state
            if len(self._instruments) > self.max_instruments:
                self._instruments.popitem(last=False)
        else:
            self._instruments.move_to_end(key)
            state.feed_mode = feed_mode
            state.is_low_activity = is_low_activity

        state.last_received_at = ts
        if is_quote:
            state.last_valid_quote_at = ts
        if has_depth:
            state.last_valid_depth_at = ts
        state.is_stale = False
        state.staleness_reason = None

    def check_observation_freshness(
        self,
        *,
        source_timestamp_utc: datetime | None,
        received_timestamp: datetime,
        session_state: MarketSessionState,
        is_low_activity: bool = False,
    ) -> list[QualityReasonCode]:
        """Evaluate freshness of an incoming observation relative to heartbeat, connection, and session."""
        reasons: list[QualityReasonCode] = []

        if not self.ws_connected:
            reasons.append(QualityReasonCode.FEED_DISCONNECTED)
            return reasons

        if self.last_heartbeat_at is not None:
            hb_age = (received_timestamp - self.last_heartbeat_at).total_seconds()
            if hb_age > self.heartbeat_timeout_seconds:
                reasons.append(QualityReasonCode.MISSING_HEARTBEAT)

        if session_state in (MarketSessionState.CLOSED, MarketSessionState.HOLIDAY):
            return reasons

        if source_timestamp_utc is not None:
            age_seconds = (received_timestamp - source_timestamp_utc).total_seconds()
            threshold = (
                self.low_activity_stale_seconds
                if is_low_activity
                else self.default_stale_seconds
            )
            if age_seconds > threshold:
                reasons.append(
                    QualityReasonCode.LOW_ACTIVITY_INSTRUMENT
                    if is_low_activity and age_seconds <= self.low_activity_stale_seconds * 2
                    else QualityReasonCode.STALE_FEED
                )
        return reasons

    def evaluate_instrument_staleness(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        session_state: MarketSessionState,
        now: datetime | None = None,
    ) -> InstrumentStalenessState:
        """Compute current staleness status for a tracked instrument."""
        current = now or datetime.now(timezone.utc)
        key = f"{provider_code}|{instrument_key}"
        state = self._instruments.get(key)
        if state is None:
            return InstrumentStalenessState(
                provider_code=provider_code,
                provider_instrument_key=instrument_key,
                is_stale=False,
                staleness_reason="NO_OBSERVATIONS_YET",
            )
        if session_state in (MarketSessionState.CLOSED, MarketSessionState.HOLIDAY):
            state.is_stale = False
            state.staleness_reason = "MARKET_CLOSED"
            return state
        if not self.ws_connected:
            state.is_stale = True
            state.staleness_reason = "FEED_DISCONNECTED"
            return state
        if state.last_received_at is not None:
            age = (current - state.last_received_at).total_seconds()
            threshold = (
                self.low_activity_stale_seconds
                if state.is_low_activity
                else self.default_stale_seconds
            )
            if age > threshold:
                state.is_stale = True
                state.staleness_reason = (
                    "LOW_ACTIVITY" if state.is_low_activity else "STALE_DATA"
                )
            else:
                state.is_stale = False
                state.staleness_reason = None
        return state

    def list_states(self) -> list[InstrumentStalenessState]:
        """Return tracked per-instrument staleness states."""
        return list(self._instruments.values())
