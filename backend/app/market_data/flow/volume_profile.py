"""Descriptive volume-surge analyzer using prior historical baselines (zero look-ahead)."""

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from app.market_data.flow.enums import VolumeSurgeStatus
from app.market_data.flow.schemas import (
    MarketFlowAggregateSchema,
    VolumeSurgeSchema,
)
from app.market_data.flow.windows import TIMEFRAME_SECONDS


class VolumeSurgeAnalyzer:
    """Compares current window classified volume against prior completed windows."""

    def __init__(self, *, min_baseline_samples: int = 3) -> None:
        self.min_baseline_samples = min_baseline_samples

    def compute_surge(
        self,
        current: MarketFlowAggregateSchema,
        historical_windows: list[MarketFlowAggregateSchema],
        *,
        as_of: datetime | None = None,
    ) -> VolumeSurgeSchema:
        """Compute surge ratio with partial-window normalization and no look-ahead bias."""
        eligible_history = [
            w
            for w in historical_windows
            if w.provider_instrument_key == current.provider_instrument_key
            and w.timeframe == current.timeframe
            and w.window_end <= current.window_start
            and w.classified_quantity > Decimal("0")
        ]

        tf_sec = TIMEFRAME_SECONDS.get(current.timeframe, 60)
        elapsed_frac = 1.0
        if as_of is not None and as_of < current.window_end:
            elapsed = max(0.0, (as_of - current.window_start).total_seconds())
            elapsed_frac = max(0.05, min(1.0, elapsed / float(tf_sec)))

        norm_current = (
            current.classified_quantity / Decimal(str(elapsed_frac))
        ).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)

        if len(eligible_history) < self.min_baseline_samples:
            return VolumeSurgeSchema(
                provider_code=current.provider_code,
                provider_instrument_key=current.provider_instrument_key,
                timeframe=current.timeframe,
                window_start=current.window_start,
                current_classified_volume=current.classified_quantity,
                normalized_current_volume=norm_current,
                baseline_sample_count=len(eligible_history),
                status=VolumeSurgeStatus.INSUFFICIENT_BASELINE,
                elapsed_fraction=round(elapsed_frac, 4),
            )

        avg_baseline = (
            sum((w.classified_quantity for w in eligible_history), Decimal("0"))
            / Decimal(len(eligible_history))
        ).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)

        if avg_baseline <= Decimal("0"):
            return VolumeSurgeSchema(
                provider_code=current.provider_code,
                provider_instrument_key=current.provider_instrument_key,
                timeframe=current.timeframe,
                window_start=current.window_start,
                current_classified_volume=current.classified_quantity,
                normalized_current_volume=norm_current,
                baseline_avg_volume=Decimal("0"),
                baseline_sample_count=len(eligible_history),
                status=VolumeSurgeStatus.ZERO_BASELINE,
                elapsed_fraction=round(elapsed_frac, 4),
            )

        ratio = (norm_current / avg_baseline).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        pct_dev = ((ratio - Decimal("1")) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return VolumeSurgeSchema(
            provider_code=current.provider_code,
            provider_instrument_key=current.provider_instrument_key,
            timeframe=current.timeframe,
            window_start=current.window_start,
            current_classified_volume=current.classified_quantity,
            normalized_current_volume=norm_current,
            baseline_avg_volume=avg_baseline,
            volume_ratio=ratio,
            pct_deviation=pct_dev,
            baseline_sample_count=len(eligible_history),
            status=VolumeSurgeStatus.VALID,
            elapsed_fraction=round(elapsed_frac, 4),
        )
