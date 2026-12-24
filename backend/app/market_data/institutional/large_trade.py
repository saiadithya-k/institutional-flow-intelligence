"""Detector D: Instrument-relative large-trade detection using robust median + MAD."""

from statistics import median

from app.market_data.flow.enums import AggressorSide
from app.market_data.flow.schemas import TradeFlowClassificationResult
from app.market_data.institutional.enums import (
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
)
from app.market_data.institutional.schemas import DetectorEvidenceRecord


def detect_large_trades(
    trades: list[TradeFlowClassificationResult],
    historical_baseline_trades: list[TradeFlowClassificationResult],
    *,
    min_baseline_trades: int = 10,
    mad_multiplier: float = 5.0,
) -> DetectorEvidenceRecord:
    """Identify unusually large executions relative to the instrument's robust median/MAD baseline."""
    if not trades:
        raise ValueError("At least one trade is required.")

    sample = trades[-1]
    if len(historical_baseline_trades) < min_baseline_trades:
        return DetectorEvidenceRecord(
            detector_name="large_trade",
            evidence_category="LARGE_TRADE_ACTIVITY",
            status=DetectorStatus.INSUFFICIENT_DATA,
            direction=DetectionDirection.UNKNOWN,
            provider_code=sample.provider_code,
            provider_instrument_key=sample.provider_instrument_key,
            market="UNKNOWN",
            timeframe="trade",
            reason_codes=["INSUFFICIENT_TRADE_BASELINE"],
            metadata={"baseline_trades": len(historical_baseline_trades)},
        )

    sizes = sorted(float(t.trade_quantity) for t in historical_baseline_trades)
    med = median(sizes)
    mad = median(abs(s - med) for s in sizes)
    # Fallback floor when MAD == 0 (many identical-lot trades)
    scale = mad if mad > 0 else max(med * 0.25, 1e-6)
    threshold = med + mad_multiplier * scale

    large = [t for t in trades if float(t.trade_quantity) >= threshold]
    if not large:
        return DetectorEvidenceRecord(
            detector_name="large_trade",
            evidence_category="LARGE_TRADE_ACTIVITY",
            status=DetectorStatus.NOT_TRIGGERED,
            direction=DetectionDirection.NEUTRAL,
            provider_code=sample.provider_code,
            provider_instrument_key=sample.provider_instrument_key,
            market="UNKNOWN",
            timeframe="trade",
            observed_metric=max(float(t.trade_quantity) for t in trades),
            baseline_metric=round(med, 4),
            threshold=round(threshold, 4),
            reason_codes=["NORMAL_TRADE_SIZES"],
        )

    buy_large = sum(float(t.trade_quantity) for t in large if t.aggressor_side == AggressorSide.BUY_INITIATED)
    sell_large = sum(float(t.trade_quantity) for t in large if t.aggressor_side == AggressorSide.SELL_INITIATED)
    unk_large = sum(float(t.trade_quantity) for t in large if t.aggressor_side == AggressorSide.UNKNOWN)

    if buy_large > sell_large and buy_large > 0:
        direction = DetectionDirection.BUY_SIDE
    elif sell_large > buy_large and sell_large > 0:
        direction = DetectionDirection.SELL_SIDE
    else:
        direction = DetectionDirection.UNKNOWN

    max_qty = max(float(t.trade_quantity) for t in large)
    conf = 0.70 if direction != DetectionDirection.UNKNOWN else 0.45
    cat = (
        DetectionConfidenceCategory.MEDIUM
        if direction != DetectionDirection.UNKNOWN
        else DetectionConfidenceCategory.LOW
    )

    return DetectorEvidenceRecord(
        detector_name="large_trade",
        evidence_category="LARGE_TRADE_ACTIVITY",
        status=DetectorStatus.TRIGGERED,
        direction=direction,
        provider_code=sample.provider_code,
        provider_instrument_key=sample.provider_instrument_key,
        market="UNKNOWN",
        timeframe="trade",
        observed_metric=round(max_qty, 4),
        baseline_metric=round(med, 4),
        threshold=round(threshold, 4),
        measured_deviation=round((max_qty - med) / scale, 2),
        confidence_score=conf,
        confidence_category=cat,
        reason_codes=["LARGE_EXECUTION_DETECTED"],
        supporting_references=[t.trade_fingerprint for t in large[-100:]],
        metadata={
            "large_trade_count": len(large),
            "buy_large_qty": buy_large,
            "sell_large_qty": sell_large,
            "unknown_large_qty": unk_large,
        },
    )
