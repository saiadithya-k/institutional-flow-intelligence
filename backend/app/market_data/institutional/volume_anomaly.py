"""Detector A: Unusual classified execution volume relative to historical baseline."""

from decimal import Decimal
import math

from app.market_data.institutional.enums import (
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
)
from app.market_data.institutional.schemas import (
    DetectionInputContract,
    DetectorEvidenceRecord,
)


def detect_volume_anomaly(
    current: DetectionInputContract,
    historical_windows: list[DetectionInputContract],
    *,
    min_baseline_samples: int = 3,
    surge_threshold: float = 2.0,
) -> DetectorEvidenceRecord:
    """Detect unusual classified volume using only prior completed same-instrument windows."""
    eligible_hist = [
        w
        for w in historical_windows
        if w.provider_instrument_key == current.provider_instrument_key
        and w.timeframe == current.timeframe
        and w.window_end <= current.window_start
        and (w.buy_quantity + w.sell_quantity) > Decimal("0")
    ]
    current_vol = float(current.buy_quantity + current.sell_quantity)
    elapsed_frac = max(0.05, min(1.0, float(current.elapsed_fraction)))
    norm_current = current_vol / elapsed_frac

    direction = (
        DetectionDirection.BUY_SIDE
        if current.volume_delta > Decimal("0")
        else (
            DetectionDirection.SELL_SIDE
            if current.volume_delta < Decimal("0")
            else DetectionDirection.NEUTRAL
        )
    )

    if len(eligible_hist) < min_baseline_samples:
        return DetectorEvidenceRecord(
            detector_name="volume_anomaly",
            evidence_category="VOLUME_ANOMALY",
            status=DetectorStatus.INSUFFICIENT_DATA,
            direction=direction,
            provider_code=current.provider_code,
            provider_instrument_key=current.provider_instrument_key,
            market=current.market,
            timeframe=current.timeframe,
            observed_metric=round(norm_current, 4),
            threshold=surge_threshold,
            classification_coverage=current.classification_coverage,
            unknown_ratio=float(current.unknown_ratio) if current.unknown_ratio is not None else None,
            reason_codes=["INSUFFICIENT_BASELINE"],
            metadata={"baseline_samples": len(eligible_hist)},
        )

    hist_vols = [float(w.buy_quantity + w.sell_quantity) for w in eligible_hist]
    avg_vol = sum(hist_vols) / len(hist_vols)
    if avg_vol <= 0.0:
        return DetectorEvidenceRecord(
            detector_name="volume_anomaly",
            evidence_category="VOLUME_ANOMALY",
            status=DetectorStatus.INSUFFICIENT_DATA,
            direction=direction,
            provider_code=current.provider_code,
            provider_instrument_key=current.provider_instrument_key,
            market=current.market,
            timeframe=current.timeframe,
            observed_metric=round(norm_current, 4),
            baseline_metric=0.0,
            reason_codes=["ZERO_BASELINE"],
        )

    variance = sum((v - avg_vol) ** 2 for v in hist_vols) / len(hist_vols)
    std_vol = math.sqrt(variance)
    ratio = norm_current / avg_vol
    pct_dev = (ratio - 1.0) * 100.0
    triggered = ratio >= surge_threshold

    conf = 0.0
    cat = DetectionConfidenceCategory.INSUFFICIENT
    if triggered:
        conf = min(0.85, 0.55 + min(0.30, (ratio - surge_threshold) * 0.10))
        cat = (
            DetectionConfidenceCategory.HIGH
            if conf >= 0.75
            else DetectionConfidenceCategory.MEDIUM
        )

    return DetectorEvidenceRecord(
        detector_name="volume_anomaly",
        evidence_category="VOLUME_ANOMALY",
        status=DetectorStatus.TRIGGERED if triggered else DetectorStatus.NOT_TRIGGERED,
        direction=direction,
        provider_code=current.provider_code,
        provider_instrument_key=current.provider_instrument_key,
        market=current.market,
        timeframe=current.timeframe,
        observed_metric=round(norm_current, 4),
        baseline_metric=round(avg_vol, 4),
        threshold=surge_threshold,
        measured_deviation=round(ratio, 4),
        classification_coverage=current.classification_coverage,
        unknown_ratio=float(current.unknown_ratio) if current.unknown_ratio is not None else None,
        confidence_score=round(conf, 4),
        confidence_category=cat,
        reason_codes=["VOLUME_SURGE"] if triggered else ["NORMAL_VOLUME"],
        supporting_references=[f"window:{current.window_start.isoformat()}"],
        metadata={
            "std_dev": round(std_vol, 4),
            "pct_deviation": round(pct_dev, 2),
            "baseline_samples": len(eligible_hist),
        },
    )
