"""Detector C: Sustained directional buying or selling pressure across consecutive windows."""

from decimal import Decimal

from app.market_data.flow.enums import AggregateStatus
from app.market_data.institutional.enums import (
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
)
from app.market_data.institutional.schemas import (
    DetectionInputContract,
    DetectorEvidenceRecord,
)


def detect_sustained_flow(
    windows: list[DetectionInputContract],
    *,
    min_consecutive_windows: int = 3,
    min_coverage: float = 0.60,
    min_abs_imbalance: float = 0.20,
) -> DetectorEvidenceRecord:
    """Detect consecutive directional flow windows while excluding invalid/low-coverage windows."""
    if not windows:
        raise ValueError("At least one window is required for sustained flow detection.")

    latest = windows[-1]
    valid_windows = [
        w
        for w in windows
        if w.aggregate_status in (AggregateStatus.OPEN, AggregateStatus.PROVISIONAL, AggregateStatus.FINAL)
        and (w.buy_quantity + w.sell_quantity) > Decimal("0")
    ]
    if len(valid_windows) < min_consecutive_windows:
        return DetectorEvidenceRecord(
            detector_name="sustained_flow",
            evidence_category="SUSTAINED_FLOW",
            status=DetectorStatus.INSUFFICIENT_DATA,
            direction=DetectionDirection.UNKNOWN,
            provider_code=latest.provider_code,
            provider_instrument_key=latest.provider_instrument_key,
            market=latest.market,
            timeframe=latest.timeframe,
            reason_codes=["INSUFFICIENT_CONSECUTIVE_WINDOWS"],
            metadata={"valid_windows": len(valid_windows)},
        )

    tail = valid_windows[-min_consecutive_windows:]
    if any(w.classification_coverage < min_coverage for w in tail):
        return DetectorEvidenceRecord(
            detector_name="sustained_flow",
            evidence_category="SUSTAINED_FLOW",
            status=DetectorStatus.INSUFFICIENT_DATA,
            direction=DetectionDirection.UNKNOWN,
            provider_code=latest.provider_code,
            provider_instrument_key=latest.provider_instrument_key,
            market=latest.market,
            timeframe=latest.timeframe,
            classification_coverage=min(w.classification_coverage for w in tail),
            reason_codes=["HIGH_UNKNOWN_RATIO_OR_LOW_COVERAGE"],
        )

    all_buy = all(
        w.volume_delta > Decimal("0")
        and w.volume_imbalance is not None
        and float(w.volume_imbalance) >= min_abs_imbalance
        for w in tail
    )
    all_sell = all(
        w.volume_delta < Decimal("0")
        and w.volume_imbalance is not None
        and float(w.volume_imbalance) <= -min_abs_imbalance
        for w in tail
    )

    if all_buy:
        direction = DetectionDirection.BUY_SIDE
        triggered = True
    elif all_sell:
        direction = DetectionDirection.SELL_SIDE
        triggered = True
    else:
        direction = DetectionDirection.NEUTRAL
        triggered = False

    avg_imb = sum(abs(float(w.volume_imbalance or 0)) for w in tail) / len(tail)
    conf = min(0.85, 0.55 + avg_imb * 0.30) if triggered else 0.0
    cat = (
        DetectionConfidenceCategory.HIGH
        if conf >= 0.75
        else (DetectionConfidenceCategory.MEDIUM if triggered else DetectionConfidenceCategory.INSUFFICIENT)
    )

    return DetectorEvidenceRecord(
        detector_name="sustained_flow",
        evidence_category="SUSTAINED_FLOW",
        status=DetectorStatus.TRIGGERED if triggered else DetectorStatus.NOT_TRIGGERED,
        direction=direction,
        provider_code=latest.provider_code,
        provider_instrument_key=latest.provider_instrument_key,
        market=latest.market,
        timeframe=latest.timeframe,
        observed_metric=round(avg_imb, 4),
        threshold=min_abs_imbalance,
        classification_coverage=min(w.classification_coverage for w in tail),
        confidence_score=round(conf, 4),
        confidence_category=cat,
        reason_codes=[f"SUSTAINED_{direction.value}"] if triggered else ["ALTERNATING_OR_WEAK_FLOW"],
        supporting_references=[f"window:{w.window_start.isoformat()}" for w in tail],
    )
