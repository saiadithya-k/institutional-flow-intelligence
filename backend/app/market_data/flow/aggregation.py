"""Time-windowed order-flow aggregation engine consuming eligible M2.3.1 observations."""

from datetime import datetime, timezone
from decimal import Decimal
import time

from app.market_data.flow.cumulative_delta import CumulativeDeltaTracker
from app.market_data.flow.delta import compute_delta_and_reconcile
from app.market_data.flow.enums import (
    AggregateStatus,
    AggressorSide,
    CvdResetPolicy,
)
from app.market_data.flow.imbalance import (
    compute_trade_value_imbalance,
    compute_unknown_ratio,
    compute_volume_imbalance,
)
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow.schemas import (
    MarketFlowAggregateSchema,
    OrderFlowAggregationMetrics,
    TradeFlowClassificationResult,
)
from app.market_data.flow.windows import compute_window_bounds


class VolumeOrderFlowAggregator:
    """Aggregates eligible M2.3.1 classified trades into non-overlapping time windows."""

    def __init__(
        self,
        *,
        cvd_tracker: CumulativeDeltaTracker | None = None,
        calculation_version: str = "2.3.2",
    ) -> None:
        self.cvd_tracker = cvd_tracker or CumulativeDeltaTracker()
        self.calculation_version = calculation_version
        self._windows: dict[tuple[str, str, str, datetime], MarketFlowAggregateSchema] = {}
        self._window_trades: dict[tuple[str, str, str, datetime], list[TradeFlowClassificationResult]] = {}
        self._seen_fingerprints: set[tuple[str, str, str]] = set()
        self.metrics = OrderFlowAggregationMetrics()
        self._total_latency_ms: float = 0.0

    @staticmethod
    def is_eligible(trade: TradeFlowClassificationResult) -> tuple[bool, str]:
        """Verify M2.3.1/M2.2.8 eligibility without reinterpreting raw provider messages."""
        cap = get_provider_trade_capability(trade.provider_code)
        if cap is not None and not cap.trade_level_supported:
            return False, f"Provider '{trade.provider_code}' lacks verified trade-level executions."
        if trade.validation_status not in ("ACCEPTED", "ACCEPTED_WITH_WARNINGS"):
            return False, f"Ineligible quality validation status '{trade.validation_status}'."
        if trade.trade_price <= Decimal("0") or trade.trade_quantity <= Decimal("0"):
            return False, "Non-positive trade price or quantity."
        return True, "ELIGIBLE"

    def ingest_trade(
        self,
        trade: TradeFlowClassificationResult,
        *,
        timeframe: str = "1m",
        market: str = "UNITED_STATES",
        reset_policy: CvdResetPolicy = CvdResetPolicy.SESSION,
        segment: str = "NSE_EQ",
    ) -> MarketFlowAggregateSchema | None:
        """Ingest an eligible classified trade into its window and update CVD."""
        t0 = time.perf_counter()
        eligible, _reason = self.is_eligible(trade)
        if not eligible:
            self.metrics.ineligible_trades_skipped += 1
            return None

        fp_key = (trade.provider_code, trade.trade_fingerprint, timeframe)
        if fp_key in self._seen_fingerprints:
            self.metrics.duplicate_trades_skipped += 1
            return None
        self._seen_fingerprints.add(fp_key)

        w_start, w_end = compute_window_bounds(
            trade.source_timestamp,
            timeframe,
            market=market,
        )
        w_key = (trade.provider_code, trade.provider_instrument_key, timeframe, w_start)
        bucket = self._window_trades.setdefault(w_key, [])
        in_order = not bucket or trade.source_timestamp >= bucket[-1].source_timestamp
        bucket.append(trade)
        if not in_order:
            bucket.sort(key=lambda x: x.source_timestamp)

        cvd_state, is_late = self.cvd_tracker.apply_trade(
            trade,
            market=market,
            timeframe=timeframe,
            reset_policy=reset_policy,
            segment=segment,
        )
        if is_late:
            self.metrics.late_events_processed += 1

        # An in-order trade only adds to the running totals. Re-adding the whole window each time
        # gets slower with every trade, which matters for the 1d window.
        previous = self._windows.get(w_key) if in_order else None
        agg = self._build_aggregate(
            w_key=w_key,
            w_end=w_end,
            market=market,
            trades=[trade] if previous is not None else bucket,
            cvd_vol=cvd_state.cvd_volume,
            cvd_val=cvd_state.cvd_value,
            status=AggregateStatus.PROVISIONAL if is_late else AggregateStatus.OPEN,
            base=previous,
        )
        self._windows[w_key] = agg
        self.metrics.eligible_trades_processed += 1
        self._total_latency_ms += (time.perf_counter() - t0) * 1000.0
        self.metrics.average_aggregation_latency_ms = round(
            self._total_latency_ms / self.metrics.eligible_trades_processed, 3
        )
        return agg

    def trades_in(self, window: MarketFlowAggregateSchema) -> list[TradeFlowClassificationResult]:
        """Return the trades counted in a window, oldest first."""
        key = (
            window.provider_code,
            window.provider_instrument_key,
            window.timeframe,
            window.window_start,
        )
        return list(self._window_trades.get(key, []))

    def restore_window(self, window: MarketFlowAggregateSchema) -> bool:
        """Add a saved window as history. Returns False if that window is already loaded."""
        key = (
            window.provider_code,
            window.provider_instrument_key,
            window.timeframe,
            window.window_start,
        )
        if key in self._windows:
            return False
        self._windows[key] = window
        return True

    def finalize_window(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        timeframe: str,
        window_start: datetime,
    ) -> MarketFlowAggregateSchema | None:
        """Mark a completed window as FINAL."""
        w_key = (provider_code, instrument_key, timeframe, window_start)
        agg = self._windows.get(w_key)
        if agg is None:
            return None
        agg.status = AggregateStatus.FINAL
        return agg

    def rebuild_instrument(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        timeframe: str,
        market: str = "UNITED_STATES",
        reset_policy: CvdResetPolicy = CvdResetPolicy.SESSION,
        segment: str = "NSE_EQ",
    ) -> list[MarketFlowAggregateSchema]:
        """Deterministically rebuild all windows for an instrument/timeframe."""
        self.metrics.rebuild_count += 1
        matching = sorted(
            [k for k in self._windows if k[:3] == (provider_code, instrument_key, timeframe)],
            key=lambda k: k[3],
        )
        cvd_state = self.cvd_tracker.recompute(
            provider_code=provider_code,
            instrument_key=instrument_key,
            market=market,
            timeframe=timeframe,
            reset_policy=reset_policy,
            segment=segment,
        )
        rebuilt: list[MarketFlowAggregateSchema] = []
        for k in matching:
            trades = sorted(self._window_trades.get(k, []), key=lambda t: t.source_timestamp)
            _, w_end = compute_window_bounds(k[3], timeframe, market=market)
            agg = self._build_aggregate(
                w_key=k,
                w_end=w_end,
                market=market,
                trades=trades,
                cvd_vol=cvd_state.cvd_volume,
                cvd_val=cvd_state.cvd_value,
                status=AggregateStatus.FINAL,
            )
            self._windows[k] = agg
            rebuilt.append(agg)
        return rebuilt

    def _build_aggregate(
        self,
        *,
        w_key: tuple[str, str, str, datetime],
        w_end: datetime,
        market: str,
        trades: list[TradeFlowClassificationResult],
        cvd_vol: Decimal,
        cvd_val: Decimal,
        status: AggregateStatus,
        base: MarketFlowAggregateSchema | None = None,
    ) -> MarketFlowAggregateSchema:
        """Build a window from its trades, or add `trades` to the totals already in `base`."""
        provider_code, inst_key, timeframe, w_start = w_key
        buy_cnt = sell_cnt = unk_cnt = 0
        buy_qty = sell_qty = unk_qty = Decimal("0")
        buy_val = sell_val = unk_val = Decimal("0")
        if base is not None:
            buy_cnt, sell_cnt, unk_cnt = base.buy_trade_count, base.sell_trade_count, base.unknown_trade_count
            buy_qty, sell_qty, unk_qty = base.buy_quantity, base.sell_quantity, base.unknown_quantity
            buy_val, sell_val, unk_val = base.buy_trade_value, base.sell_trade_value, base.unknown_trade_value

        for t in trades:
            if t.aggressor_side == AggressorSide.BUY_INITIATED:
                buy_cnt += 1
                buy_qty += t.trade_quantity
                buy_val += t.trade_value
            elif t.aggressor_side == AggressorSide.SELL_INITIATED:
                sell_cnt += 1
                sell_qty += t.trade_quantity
                sell_val += t.trade_value
            else:
                unk_cnt += 1
                unk_qty += t.trade_quantity
                unk_val += t.trade_value

        delta = compute_delta_and_reconcile(
            buy_count=buy_cnt,
            sell_count=sell_cnt,
            unknown_count=unk_cnt,
            buy_quantity=buy_qty,
            sell_quantity=sell_qty,
            unknown_quantity=unk_qty,
            buy_value=buy_val,
            sell_value=sell_val,
            unknown_value=unk_val,
        )
        if delta.reconciliation_warnings:
            self.metrics.reconciliation_warnings += len(delta.reconciliation_warnings)

        prices = [t.trade_price for t in trades]
        if base is not None and base.open_price is not None:
            prices = [base.open_price, base.high_price, base.low_price, *prices]
        coverage = (
            round(float(delta.classified_quantity / delta.total_quantity), 4)
            if delta.total_quantity > Decimal("0")
            else 0.0
        )
        sample = trades[-1]
        return MarketFlowAggregateSchema(
            provider_code=provider_code,
            instrument_id=sample.instrument_id,
            provider_instrument_key=inst_key,
            market=market,
            timeframe=timeframe,
            window_start=w_start,
            window_end=w_end,
            status=status,
            calculation_version=self.calculation_version,
            source_watermark=sample.source_timestamp,
            total_trade_count=delta.total_count,
            buy_trade_count=delta.buy_count,
            sell_trade_count=delta.sell_count,
            unknown_trade_count=delta.unknown_count,
            total_quantity=delta.total_quantity,
            classified_quantity=delta.classified_quantity,
            buy_quantity=delta.buy_quantity,
            sell_quantity=delta.sell_quantity,
            unknown_quantity=delta.unknown_quantity,
            total_trade_value=delta.total_value,
            buy_trade_value=delta.buy_value,
            sell_trade_value=delta.sell_value,
            unknown_trade_value=delta.unknown_value,
            volume_delta=delta.volume_delta,
            trade_value_delta=delta.trade_value_delta,
            volume_imbalance=compute_volume_imbalance(delta.buy_quantity, delta.sell_quantity),
            trade_value_imbalance=compute_trade_value_imbalance(delta.buy_value, delta.sell_value),
            unknown_ratio=compute_unknown_ratio(delta.unknown_quantity, delta.total_quantity),
            cvd_volume=cvd_vol,
            cvd_value=cvd_val,
            open_price=prices[0] if prices else None,
            high_price=max(prices) if prices else None,
            low_price=min(prices) if prices else None,
            close_price=prices[-1] if prices else None,
            classification_coverage=coverage,
            quality_warnings=delta.reconciliation_warnings,
            data_classification=sample.data_classification,
            entitlement_reference=sample.entitlement_reference,
        )

    def list_aggregates(
        self,
        *,
        instrument_key: str | None = None,
        provider_code: str | None = None,
        market: str | None = None,
        timeframe: str | None = None,
        status: AggregateStatus | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> list[MarketFlowAggregateSchema]:
        """Query stored aggregates ordered by window_start ascending."""
        items = list(self._windows.values())
        if instrument_key:
            items = [a for a in items if a.provider_instrument_key == instrument_key]
        if provider_code:
            p = provider_code.strip().upper()
            items = [a for a in items if a.provider_code == p]
        if market:
            m = market.strip().upper()
            items = [a for a in items if a.market == m]
        if timeframe:
            tf = timeframe.strip().lower()
            items = [a for a in items if a.timeframe == tf]
        if status:
            items = [a for a in items if a.status == status]
        if start_time:
            items = [a for a in items if a.window_start >= start_time]
        if end_time:
            items = [a for a in items if a.window_end <= end_time]
        return sorted(items, key=lambda a: a.window_start)
