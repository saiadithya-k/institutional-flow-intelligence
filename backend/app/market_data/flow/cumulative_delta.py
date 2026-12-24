"""Deterministic per-instrument Cumulative Volume Delta (CVD) tracker with session reset."""

from collections import deque
from datetime import datetime, timezone
from decimal import Decimal

from app.market_data.flow.enums import AggressorSide, CvdResetPolicy
from app.market_data.flow.schemas import (
    CvdStateSchema,
    TradeFlowClassificationResult,
)
from app.market_data.providers.upstox.constants import IST_TIMEZONE
from app.market_data.quality.enums import MarketSessionState
from app.market_data.quality.session_validator import IndianMarketSessionValidator

# Trades kept per instrument and timeframe for recomputing. The running totals cover every trade.
MAX_HISTORY_TRADES = 10_000


class CumulativeDeltaTracker:
    """Maintains independent CVD per instrument, timeframe, and reset policy."""

    def __init__(
        self,
        *,
        default_reset_policy: CvdResetPolicy = CvdResetPolicy.SESSION,
        session_validator: IndianMarketSessionValidator | None = None,
        max_seen_fingerprints: int = 50_000,
    ) -> None:
        self.default_reset_policy = default_reset_policy
        self.session_validator = session_validator or IndianMarketSessionValidator()
        self._states: dict[tuple[str, str, str, CvdResetPolicy], CvdStateSchema] = {}
        self._seen_order: deque[str] = deque(maxlen=max_seen_fingerprints)
        self._seen_set: set[str] = set()
        self._history: dict[tuple[str, str, str], list[TradeFlowClassificationResult]] = {}
        self._trimmed: set[tuple[str, str, str]] = set()

    def _resolve_session_key(
        self,
        *,
        market: str,
        segment: str,
        timestamp_utc: datetime,
        current_session_key: str | None,
    ) -> str | None:
        ts = timestamp_utc if timestamp_utc.tzinfo else timestamp_utc.replace(tzinfo=timezone.utc)
        if market.strip().upper() == "INDIA":
            state, _ = self.session_validator.get_session_state(
                segment=segment,
                timestamp_utc=ts,
            )
            if state == MarketSessionState.UNKNOWN:
                # Never invent a reset boundary when market session is UNKNOWN
                return current_session_key
            return ts.astimezone(IST_TIMEZONE).date().isoformat()
        return ts.date().isoformat()

    def apply_trade(
        self,
        trade: TradeFlowClassificationResult,
        *,
        market: str = "UNITED_STATES",
        timeframe: str = "1m",
        reset_policy: CvdResetPolicy | None = None,
        segment: str = "NSE_EQ",
    ) -> tuple[CvdStateSchema, bool]:
        """Apply an eligible classified trade to CVD; returns (state, is_late_event)."""
        policy = reset_policy or self.default_reset_policy
        dedup_key = f"{trade.provider_code}|{trade.trade_fingerprint}|{timeframe}|{policy.value}"
        key = (trade.provider_code, trade.provider_instrument_key, timeframe, policy)

        if dedup_key in self._seen_set:
            existing = self._states.get(key)
            if existing is not None:
                return existing.model_copy(), False

        if len(self._seen_order) == self._seen_order.maxlen:
            oldest = self._seen_order.popleft()
            self._seen_set.discard(oldest)
        self._seen_order.append(dedup_key)
        self._seen_set.add(dedup_key)

        hist_key = (trade.provider_code, trade.provider_instrument_key, timeframe)
        hist = self._history.setdefault(hist_key, [])
        is_late = bool(hist and trade.source_timestamp < hist[-1].source_timestamp)
        hist.append(trade)
        if is_late:
            hist.sort(key=lambda t: t.source_timestamp)
        if len(hist) >= MAX_HISTORY_TRADES * 2:
            del hist[:-MAX_HISTORY_TRADES]
            self._trimmed.add(hist_key)
        if is_late and hist_key not in self._trimmed:
            return self.recompute(
                provider_code=trade.provider_code,
                instrument_key=trade.provider_instrument_key,
                market=market,
                timeframe=timeframe,
                reset_policy=policy,
                segment=segment,
            ), True

        state = self._states.get(key)
        if state is None:
            state = CvdStateSchema(
                provider_code=trade.provider_code,
                provider_instrument_key=trade.provider_instrument_key,
                market=market,
                timeframe=timeframe,
                reset_policy=policy,
            )
            self._states[key] = state

        if policy == CvdResetPolicy.SESSION:
            new_sess = self._resolve_session_key(
                market=market,
                segment=segment,
                timestamp_utc=trade.source_timestamp,
                current_session_key=state.session_key,
            )
            if is_late and state.session_key is not None and new_sess != state.session_key:
                # It belongs to an earlier session, so today's running total stays the same.
                state.trade_count += 1
                return state.model_copy(), True
            if state.session_key is not None and new_sess is not None and new_sess != state.session_key:
                state.cvd_volume = Decimal("0")
                state.cvd_value = Decimal("0")
            if new_sess is not None:
                state.session_key = new_sess

        if trade.aggressor_side == AggressorSide.BUY_INITIATED:
            state.cvd_volume += trade.trade_quantity
            state.cvd_value += trade.trade_value
        elif trade.aggressor_side == AggressorSide.SELL_INITIATED:
            state.cvd_volume -= trade.trade_quantity
            state.cvd_value -= trade.trade_value

        state.trade_count += 1
        if state.source_watermark is None or trade.source_timestamp > state.source_watermark:
            state.source_watermark = trade.source_timestamp
        return state.model_copy(), is_late

    def restore(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        market: str,
        timeframe: str,
        cvd_volume: Decimal,
        cvd_value: Decimal,
        trade_count: int,
        as_of: datetime,
        segment: str = "NSE_EQ",
    ) -> None:
        """Start from a saved session total. The trades behind it are not kept in memory."""
        policy = self.default_reset_policy
        self._states[(provider_code, instrument_key, timeframe, policy)] = CvdStateSchema(
            provider_code=provider_code,
            provider_instrument_key=instrument_key,
            market=market,
            timeframe=timeframe,
            reset_policy=policy,
            session_key=self._resolve_session_key(
                market=market, segment=segment, timestamp_utc=as_of, current_session_key=None
            ),
            cvd_volume=cvd_volume,
            cvd_value=cvd_value,
            source_watermark=as_of,
            trade_count=trade_count,
        )
        self._trimmed.add((provider_code, instrument_key, timeframe))

    def recompute(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        market: str = "UNITED_STATES",
        timeframe: str = "1m",
        reset_policy: CvdResetPolicy | None = None,
        segment: str = "NSE_EQ",
    ) -> CvdStateSchema:
        """Recompute CVD from stored history, or return the running total if history was trimmed."""
        policy = reset_policy or self.default_reset_policy
        current = self._states.get((provider_code, instrument_key, timeframe, policy))
        if current is not None and (provider_code, instrument_key, timeframe) in self._trimmed:
            return current.model_copy()
        hist = sorted(
            self._history.get((provider_code, instrument_key, timeframe), []),
            key=lambda t: t.source_timestamp,
        )
        state = CvdStateSchema(
            provider_code=provider_code,
            provider_instrument_key=instrument_key,
            market=market,
            timeframe=timeframe,
            reset_policy=policy,
        )
        for t in hist:
            if policy == CvdResetPolicy.SESSION:
                new_sess = self._resolve_session_key(
                    market=market,
                    segment=segment,
                    timestamp_utc=t.source_timestamp,
                    current_session_key=state.session_key,
                )
                if state.session_key is not None and new_sess is not None and new_sess != state.session_key:
                    state.cvd_volume = Decimal("0")
                    state.cvd_value = Decimal("0")
                if new_sess is not None:
                    state.session_key = new_sess
            if t.aggressor_side == AggressorSide.BUY_INITIATED:
                state.cvd_volume += t.trade_quantity
                state.cvd_value += t.trade_value
            elif t.aggressor_side == AggressorSide.SELL_INITIATED:
                state.cvd_volume -= t.trade_quantity
                state.cvd_value -= t.trade_value
            state.trade_count += 1
            if state.source_watermark is None or t.source_timestamp > state.source_watermark:
                state.source_watermark = t.source_timestamp

        self._states[(provider_code, instrument_key, timeframe, policy)] = state
        return state.model_copy()

    def get_state(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        timeframe: str = "1m",
        reset_policy: CvdResetPolicy | None = None,
    ) -> CvdStateSchema | None:
        policy = reset_policy or self.default_reset_policy
        st = self._states.get((provider_code, instrument_key, timeframe, policy))
        return st.model_copy() if st else None
