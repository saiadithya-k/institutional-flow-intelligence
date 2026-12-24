"""Detector E: Deterministic burst segmentation for repeated directional activity."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.market_data.flow.enums import AggressorSide
from app.market_data.flow.schemas import TradeFlowClassificationResult
from app.market_data.institutional.enums import (
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
)
from app.market_data.institutional.schemas import DetectorEvidenceRecord


@dataclass
class DirectionalBurst:
    """Segmented burst of consecutive same-side trades."""

    side: AggressorSide
    start_time: datetime
    end_time: datetime
    trade_count: int
    total_quantity: Decimal
    total_value: Decimal
    fingerprints: list[str]


def segment_directional_bursts(
    trades: list[TradeFlowClassificationResult],
    *,
    max_burst_gap_seconds: float = 5.0,
    min_trades_per_burst: int = 3,
) -> list[DirectionalBurst]:
    """Deduplicate trades and segment consecutive same-side bursts deterministically."""
    seen: set[str] = set()
    unique: list[TradeFlowClassificationResult] = []
    for t in sorted(trades, key=lambda x: x.source_timestamp):
        if t.trade_fingerprint not in seen:
            seen.add(t.trade_fingerprint)
            unique.append(t)

    bursts: list[DirectionalBurst] = []
    current_group: list[TradeFlowClassificationResult] = []

    def _flush() -> None:
        if len(current_group) >= min_trades_per_burst:
            bursts.append(
                DirectionalBurst(
                    side=current_group[0].aggressor_side,
                    start_time=current_group[0].source_timestamp,
                    end_time=current_group[-1].source_timestamp,
                    trade_count=len(current_group),
                    total_quantity=sum((x.trade_quantity for x in current_group), Decimal("0")),
                    total_value=sum((x.trade_value for x in current_group), Decimal("0")),
                    fingerprints=[x.trade_fingerprint for x in current_group],
                )
            )

    for t in unique:
        if t.aggressor_side == AggressorSide.UNKNOWN:
            _flush()
            current_group = []
            continue
        if not current_group:
            current_group = [t]
            continue
        prev = current_group[-1]
        gap = (t.source_timestamp - prev.source_timestamp).total_seconds()
        if t.aggressor_side == prev.aggressor_side and gap <= max_burst_gap_seconds:
            current_group.append(t)
        else:
            _flush()
            current_group = [t]

    _flush()
    return bursts


def detect_repeated_activity(
    trades: list[TradeFlowClassificationResult],
    *,
    max_burst_gap_seconds: float = 5.0,
    min_trades_per_burst: int = 3,
    min_burst_count: int = 2,
) -> DetectorEvidenceRecord:
    """Detect repeated directional bursts without double-counting trades."""
    if not trades:
        raise ValueError("At least one trade is required.")

    sample = trades[-1]
    bursts = segment_directional_bursts(
        trades,
        max_burst_gap_seconds=max_burst_gap_seconds,
        min_trades_per_burst=min_trades_per_burst,
    )
    buy_bursts = [b for b in bursts if b.side == AggressorSide.BUY_INITIATED]
    sell_bursts = [b for b in bursts if b.side == AggressorSide.SELL_INITIATED]

    if len(buy_bursts) >= min_burst_count and len(buy_bursts) > len(sell_bursts):
        direction = DetectionDirection.BUY_SIDE
        target = buy_bursts
        triggered = True
    elif len(sell_bursts) >= min_burst_count and len(sell_bursts) > len(buy_bursts):
        direction = DetectionDirection.SELL_SIDE
        target = sell_bursts
        triggered = True
    else:
        direction = DetectionDirection.NEUTRAL
        target = bursts
        triggered = False

    conf = min(0.80, 0.55 + len(target) * 0.08) if triggered else 0.0
    cat = (
        DetectionConfidenceCategory.HIGH
        if conf >= 0.75
        else (DetectionConfidenceCategory.MEDIUM if triggered else DetectionConfidenceCategory.INSUFFICIENT)
    )
    return DetectorEvidenceRecord(
        detector_name="repeated_activity",
        evidence_category="REPEATED_ACTIVITY",
        status=DetectorStatus.TRIGGERED if triggered else DetectorStatus.NOT_TRIGGERED,
        direction=direction,
        provider_code=sample.provider_code,
        provider_instrument_key=sample.provider_instrument_key,
        market="UNKNOWN",
        timeframe="burst",
        observed_metric=float(len(target)),
        threshold=float(min_burst_count),
        confidence_score=round(conf, 4),
        confidence_category=cat,
        reason_codes=[f"REPEATED_{direction.value}_BURSTS"] if triggered else ["NO_REPEATED_BURSTS"],
        supporting_references=[fp for b in target for fp in b.fingerprints[:5]],
        metadata={
            "buy_bursts": len(buy_bursts),
            "sell_bursts": len(sell_bursts),
            "total_burst_value": str(sum((b.total_value for b in target), Decimal("0"))),
        },
    )
