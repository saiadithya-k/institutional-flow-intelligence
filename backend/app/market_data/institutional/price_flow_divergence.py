"""Detector F: Price and classified order-flow divergence detector."""

from decimal import Decimal

from app.market_data.institutional.enums import (
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
    DivergenceCategory,
)
from app.market_data.institutional.schemas import (
    DetectionInputContract,
    DetectorEvidenceRecord,
)


def detect_price_flow_divergence(
    window: DetectionInputContract,
    *,
    min_coverage: float = 0.60,
    min_price_move_pct: float = 0.002,
    flat_price_pct: float = 0.001,
    min_imbalance: float = 0.25,
    strong_imbalance: float = 0.40,
) -> DetectorEvidenceRecord:
    """Detect divergence between price return and classified execution flow."""
    if (
        window.open_price is None
        or window.close_price is None
        or window.open_price <= Decimal("0")
        or window.close_price <= Decimal("0")
    ):
        return DetectorEvidenceRecord(
            detector_name="price_flow_divergence",
            evidence_category="PRICE_FLOW_DIVERGENCE",
            status=DetectorStatus.INSUFFICIENT_DATA,
            direction=DetectionDirection.UNKNOWN,
            provider_code=window.provider_code,
            provider_instrument_key=window.provider_instrument_key,
            market=window.market,
            timeframe=window.timeframe,
            reason_codes=["INCOMPLETE_PRICE_WINDOW"],
        )

    if window.classification_coverage < min_coverage or window.volume_imbalance is None:
        return DetectorEvidenceRecord(
            detector_name="price_flow_divergence",
            evidence_category="PRICE_FLOW_DIVERGENCE",
            status=DetectorStatus.INSUFFICIENT_DATA,
            direction=DetectionDirection.UNKNOWN,
            provider_code=window.provider_code,
            provider_instrument_key=window.provider_instrument_key,
            market=window.market,
            timeframe=window.timeframe,
            classification_coverage=window.classification_coverage,
            reason_codes=["INSUFFICIENT_TRADE_COVERAGE"],
        )

    ret = float((window.close_price - window.open_price) / window.open_price)
    imb = float(window.volume_imbalance)

    div = DivergenceCategory.NONE
    direction = DetectionDirection.NEUTRAL
    triggered = False

    if ret <= -min_price_move_pct and window.volume_delta > Decimal("0") and imb >= min_imbalance:
        div = DivergenceCategory.FALLING_PRICE_POSITIVE_FLOW
        direction = DetectionDirection.BUY_SIDE
        triggered = True
    elif ret >= min_price_move_pct and window.volume_delta < Decimal("0") and imb <= -min_imbalance:
        div = DivergenceCategory.RISING_PRICE_NEGATIVE_FLOW
        direction = DetectionDirection.SELL_SIDE
        triggered = True
    elif abs(ret) <= flat_price_pct and abs(imb) >= strong_imbalance:
        div = DivergenceCategory.FLAT_PRICE_DIRECTIONAL_FLOW
        direction = DetectionDirection.BUY_SIDE if imb > 0 else DetectionDirection.SELL_SIDE
        triggered = True

    conf = min(0.75, 0.50 + abs(imb) * 0.25) if triggered else 0.0
    cat = DetectionConfidenceCategory.MEDIUM if triggered else DetectionConfidenceCategory.INSUFFICIENT

    return DetectorEvidenceRecord(
        detector_name="price_flow_divergence",
        evidence_category="PRICE_FLOW_DIVERGENCE",
        status=DetectorStatus.TRIGGERED if triggered else DetectorStatus.NOT_TRIGGERED,
        direction=direction,
        provider_code=window.provider_code,
        provider_instrument_key=window.provider_instrument_key,
        market=window.market,
        timeframe=window.timeframe,
        observed_metric=round(ret, 6),
        baseline_metric=round(imb, 4),
        confidence_score=round(conf, 4),
        confidence_category=cat,
        reason_codes=[div.value],
        metadata={
            "price_return": round(ret, 6),
            "volume_imbalance": round(imb, 4),
            "volume_delta": str(window.volume_delta),
            "divergence_category": div.value,
        },
    )
