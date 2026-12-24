"""Detector B: Unusual executed notional trade value (currency-isolated)."""

from decimal import Decimal

from app.market_data.institutional.enums import (
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
)
from app.market_data.institutional.schemas import (
    DetectionInputContract,
    DetectorEvidenceRecord,
)


def detect_value_anomaly(
    current: DetectionInputContract,
    historical_windows: list[DetectionInputContract],
    *,
    min_baseline_samples: int = 3,
    surge_threshold: float = 2.0,
) -> DetectorEvidenceRecord:
    """Detect unusual directional notional trade value within the same currency & timeframe."""
    eligible_hist = [
        w
        for w in historical_windows
        if w.provider_instrument_key == current.provider_instrument_key
        and w.timeframe == current.timeframe
        and w.currency == current.currency
        and w.window_end <= current.window_start
        and (w.buy_trade_value + w.sell_trade_value) > Decimal("0")
    ]
    current_val = float(current.buy_trade_value + current.sell_trade_value)
    elapsed_frac = max(0.05, min(1.0, float(current.elapsed_fraction)))
    norm_current = current_val / elapsed_frac

    direction = (
        DetectionDirection.BUY_SIDE
        if current.trade_value_delta > Decimal("0")
        else (
            DetectionDirection.SELL_SIDE
            if current.trade_value_delta < Decimal("0")
            else DetectionDirection.NEUTRAL
        )
    )

    if len(eligible_hist) < min_baseline_samples:
        return DetectorEvidenceRecord(
            detector_name="value_anomaly",
            evidence_category="VALUE_ANOMALY",
            status=DetectorStatus.INSUFFICIENT_DATA,
            direction=direction,
            provider_code=current.provider_code,
            provider_instrument_key=current.provider_instrument_key,
            market=current.market,
            timeframe=current.timeframe,
            observed_metric=round(norm_current, 2),
            threshold=surge_threshold,
            reason_codes=["INSUFFICIENT_NOTIONAL_BASELINE"],
            metadata={"currency": current.currency},
        )

    avg_val = sum(float(w.buy_trade_value + w.sell_trade_value) for w in eligible_hist) / len(eligible_hist)
    if avg_val <= 0.0:
        return DetectorEvidenceRecord(
            detector_name="value_anomaly",
            evidence_category="VALUE_ANOMALY",
            status=DetectorStatus.INSUFFICIENT_DATA,
            direction=direction,
            provider_code=current.provider_code,
            provider_instrument_key=current.provider_instrument_key,
            market=current.market,
            timeframe=current.timeframe,
            reason_codes=["ZERO_NOTIONAL_BASELINE"],
        )

    ratio = norm_current / avg_val
    triggered = ratio >= surge_threshold
    conf = min(0.85, 0.55 + min(0.30, (ratio - surge_threshold) * 0.10)) if triggered else 0.0
    cat = (
        DetectionConfidenceCategory.HIGH
        if conf >= 0.75
        else (DetectionConfidenceCategory.MEDIUM if triggered else DetectionConfidenceCategory.INSUFFICIENT)
    )

    return DetectorEvidenceRecord(
        detector_name="value_anomaly",
        evidence_category="VALUE_ANOMALY",
        status=DetectorStatus.TRIGGERED if triggered else DetectorStatus.NOT_TRIGGERED,
        direction=direction,
        provider_code=current.provider_code,
        provider_instrument_key=current.provider_instrument_key,
        market=current.market,
        timeframe=current.timeframe,
        observed_metric=round(norm_current, 2),
        baseline_metric=round(avg_val, 2),
        threshold=surge_threshold,
        measured_deviation=round(ratio, 4),
        classification_coverage=current.classification_coverage,
        unknown_ratio=float(current.unknown_ratio) if current.unknown_ratio is not None else None,
        confidence_score=round(conf, 4),
        confidence_category=cat,
        reason_codes=["NOTIONAL_SURGE"] if triggered else ["NORMAL_NOTIONAL"],
        metadata={
            "currency": current.currency,
            "buy_trade_value": str(current.buy_trade_value),
            "sell_trade_value": str(current.sell_trade_value),
            "unknown_trade_value": str(current.unknown_trade_value),
        },
    )
