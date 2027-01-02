"""Explains surveillance results: what was measured, what is inferred, how fresh it is and what is missing.

It reads the outputs of the existing detectors and scoring engines. It calculates no scores of its own.
"""

from datetime import datetime

from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.institutional.enums import CandidateType, DetectorStatus
from app.market_data.institutional.schemas import InstitutionalActivityCandidateSchema
from app.surveillance.enums import SurveillanceDirection
from app.surveillance.schemas import (
    ActivityPatternItem,
    DetectorContributionItem,
    EvidenceDetail,
    TimeframeConfirmationItem,
)

TIMEFRAME_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}
MIN_STALE_SECONDS = 3600

_DETECTORS = {
    "volume_anomaly": "unusual volume",
    "value_anomaly": "unusual traded value",
    "large_trade": "large trades",
    "sustained_flow": "sustained pressure",
    "repeated_activity": "repeated similar trades",
    "accumulation_distribution": "accumulation or distribution",
    "price_flow_divergence": "price and flow divergence",
}
_BASELINE_INPUTS = {"volume_surge", "volume_percentile"}

INFERENCE_NOTICE = (
    "Inferred from trade patterns. It does not identify who traded or confirm institutional buying or selling."
)

# Detector evidence category -> (pattern, label). Every pattern comes from an existing detector.
_PATTERNS: dict[str, tuple[str, str]] = {
    "VOLUME_ANOMALY": ("ABNORMAL_VOLUME", "Abnormal volume"),
    "VALUE_ANOMALY": ("ABNORMAL_VALUE", "Abnormal traded value"),
    "SUSTAINED_FLOW": ("SUSTAINED_PRESSURE", "Sustained directional pressure"),
    "LARGE_TRADE_ACTIVITY": ("LARGE_TRADES", "Unusually large trades"),
    "LARGE_TRADE": ("LARGE_TRADES", "Unusually large trades"),
    "REPEATED_ACTIVITY": ("REPEATED_ACTIVITY", "Repeated similar trades"),
    "PRICE_FLOW_DIVERGENCE": ("PRICE_FLOW_DIVERGENCE", "Price and flow disagree"),
}


def stale_after_seconds(timeframe: str) -> int:
    """A window is stale when no newer one arrived for three times its length (at least an hour)."""
    return max(MIN_STALE_SECONDS, 3 * TIMEFRAME_SECONDS.get(timeframe, 300))


def _direction(raw: str) -> SurveillanceDirection:
    return {"BUY_SIDE": SurveillanceDirection.BUY, "SELL_SIDE": SurveillanceDirection.SELL}.get(
        raw, SurveillanceDirection.NEUTRAL if raw == "NEUTRAL" else SurveillanceDirection.UNKNOWN
    )


def find_patterns(candidates: list[InstitutionalActivityCandidateSchema]) -> list[ActivityPatternItem]:
    """List the activity patterns the detectors triggered, strongest first and one per pattern and direction."""
    best: dict[tuple[str, SurveillanceDirection], ActivityPatternItem] = {}

    def add(pattern: str, label: str, direction: SurveillanceDirection, confidence: float, tf: str) -> None:
        pct = round(confidence * 100.0 if confidence <= 1.0 else confidence, 1)
        key = (pattern, direction)
        if key not in best or pct > best[key].confidence:
            best[key] = ActivityPatternItem(
                pattern=pattern, label=label, direction=direction, confidence=pct, timeframe=tf
            )

    for cand in candidates:
        for ev in cand.evidence_records:
            if ev.status != DetectorStatus.TRIGGERED:
                continue
            direction = _direction(ev.direction.value)
            if ev.evidence_category == "ACCUMULATION_DISTRIBUTION_HYPOTHESIS":
                if direction == SurveillanceDirection.BUY:
                    add("ACCUMULATION", "Possible accumulation", direction, ev.confidence_score, ev.timeframe)
                elif direction == SurveillanceDirection.SELL:
                    add("DISTRIBUTION", "Possible distribution", direction, ev.confidence_score, ev.timeframe)
            elif ev.evidence_category in _PATTERNS:
                pattern, label = _PATTERNS[ev.evidence_category]
                add(pattern, label, direction, ev.confidence_score, ev.timeframe)
        if cand.candidate_type == CandidateType.POSSIBLE_ACCUMULATION:
            add("ACCUMULATION", "Possible accumulation", SurveillanceDirection.BUY, cand.confidence_score, cand.timeframe)
        elif cand.candidate_type == CandidateType.POSSIBLE_DISTRIBUTION:
            add("DISTRIBUTION", "Possible distribution", SurveillanceDirection.SELL, cand.confidence_score, cand.timeframe)
    # Similar evidence on both sides says nothing about direction, so it is shown once and as two-sided.
    opposite = {SurveillanceDirection.BUY: SurveillanceDirection.SELL, SurveillanceDirection.SELL: SurveillanceDirection.BUY}
    twins = {"ACCUMULATION": "DISTRIBUTION", "DISTRIBUTION": "ACCUMULATION"}
    out: dict[tuple[str, SurveillanceDirection], ActivityPatternItem] = {}
    for (pattern, direction), item in best.items():
        other = best.get((twins.get(pattern, pattern), opposite.get(direction, direction)))
        if direction in opposite and other is not None:
            if item.confidence <= other.confidence - 15:
                continue  # The other side is clearly stronger.
            if other.confidence > item.confidence - 15:
                name = "TWO_SIDED_FLOW" if pattern in twins else pattern
                label = "Both accumulation and distribution" if pattern in twins else f"{item.label} on both sides"
                out[(name, SurveillanceDirection.NEUTRAL)] = item.model_copy(
                    update={"pattern": name, "label": label, "direction": SurveillanceDirection.NEUTRAL}
                )
                continue
        out[(pattern, direction)] = item
    return sorted(out.values(), key=lambda p: -p.confidence)


def _age_text(seconds: float) -> str:
    if seconds < 90:
        return f"{int(seconds)} seconds"
    if seconds < 5400:
        return f"{int(seconds // 60)} minutes"
    if seconds < 172800:
        return f"{int(seconds // 3600)} hours"
    return f"{int(seconds // 86400)} days"


def build_evidence_detail(
    *,
    provider_code: str,
    direction: SurveillanceDirection,
    activity_score: float,
    persistence_windows: int,
    best_score: FlowStrengthScoreResult | None,
    candidates: list[InstitutionalActivityCandidateSchema],
    detectors: list[DetectorContributionItem],
    timeframes: list[TimeframeConfirmationItem],
    as_of: datetime | None,
    is_delayed: bool,
    is_stale: bool,
    is_synthetic: bool,
    now: datetime,
) -> EvidenceDetail:
    """Build the explanation shown next to every surveillance result."""
    age = max(0.0, (now - as_of).total_seconds()) if as_of else None
    freshness = "UNKNOWN" if age is None else "STALE" if is_stale else "DELAYED" if is_delayed else "FRESH"
    patterns = find_patterns(candidates)

    directional = direction in (SurveillanceDirection.BUY, SurveillanceDirection.SELL)
    supporting = [d for d in detectors if d.direction == direction] if directional else []
    opposing = (
        [d for d in detectors if d.direction not in (direction, SurveillanceDirection.UNKNOWN, SurveillanceDirection.NEUTRAL)]
        if directional
        else []
    )
    agreeing = [t.timeframe for t in timeframes if t.confirmed and t.direction == direction]
    against = [
        t.timeframe
        for t in timeframes
        if t.confirmed and directional and t.direction != direction
        and t.direction in (SurveillanceDirection.BUY, SurveillanceDirection.SELL)
    ]

    cap = get_provider_trade_capability(provider_code) if provider_code != "UNKNOWN" else None
    trade_level = bool(cap and cap.trade_level_supported)
    coverage = best_score.data_coverage if best_score else None

    # The scoring engine lists these when it has too few earlier windows to compare with.
    has_baseline = best_score is None or not _BASELINE_INPUTS & {m.lower() for m in best_score.missing_evidence}
    missing: list[str] = []
    if not has_baseline:
        missing.append("There is too little history to know what is normal for this stock, so nothing can be confirmed yet.")
    if as_of is None:
        missing.append("The data has no timestamp, so its age is unknown.")
    if is_stale and age is not None:
        missing.append(f"The newest data is {_age_text(age)} old. Treat this result as history, not as current activity.")
    elif is_delayed and age is not None:
        missing.append(f"The newest data is {_age_text(age)} old.")
    if is_synthetic:
        missing.append("This is synthetic test data, not market data.")
    if not trade_level:
        missing.append("This source has no individual trades, so buying and selling cannot be measured directly.")
    if best_score is None:
        missing.append("There is no flow-strength score yet; only detector results are available.")
    else:
        if best_score.unknown_volume_share is not None and best_score.unknown_volume_share >= 0.25:
            missing.append(
                f"{best_score.unknown_volume_share:.0%} of the volume could not be classified as buying or selling."
            )
    if not detectors:
        missing.append("No detector was triggered.")
    if len(timeframes) < 2:
        missing.append("Only one timeframe has data, so there is no multi-timeframe check.")

    if is_synthetic:
        reliability, reason = "NONE", "Synthetic test data."
    elif not trade_level:
        reliability, reason = "LOW", "The source sends price updates or bars, not individual trades."
    elif is_stale or age is None:
        reliability, reason = "LOW", "The data is old or has no timestamp."
    elif is_delayed or (best_score is not None and best_score.unknown_volume_share is not None and best_score.unknown_volume_share >= 0.25):
        reliability, reason = "MEDIUM", "Individual trades, but delayed or partly unclassified."
    else:
        reliability, reason = "HIGH", "Fresh individual trades from the exchange feed."

    why: list[str] = []
    if directional:
        side = "buying" if direction == SurveillanceDirection.BUY else "selling"
        level = "" if activity_score >= 50 else " That is low."
        why.append(f"Flow strength for {side} is {activity_score:.0f} out of 100.{level}")
        for d in supporting[:3]:
            text = _DETECTORS.get(d.detector_name, d.detector_name.replace("_", " "))
            if d.detector_name == "price_flow_divergence":
                why.append("The price did not follow the flow: price and trades point in different directions.")
            elif d.observed_metric is not None and d.baseline_metric is not None:
                why.append(f"The detector for {text} measured {d.observed_metric:,.2f} against a normal level of {d.baseline_metric:,.2f}.")
            else:
                why.append(f"The detector for {text} was triggered.")
        if agreeing:
            why.append(f"{len(agreeing)} timeframe{'s' if len(agreeing) != 1 else ''} agree: {', '.join(agreeing)}.")
        if persistence_windows >= 2:
            why.append(f"It lasted {persistence_windows} windows in a row.")
        if opposing:
            why.append(f"Against it: {', '.join(_DETECTORS.get(d.detector_name, d.detector_name.replace('_', ' ')) for d in opposing[:3])}.")
        if against:
            why.append(f"These timeframes point the other way: {', '.join(against)}.")
    else:
        why.append("Buying and selling are balanced, or there is not enough data to choose a side.")

    measured = []
    if trade_level and not is_synthetic and as_of is not None:
        measured.append("Individual trades with price, size and time")
        if best_score is not None and coverage is not None:
            measured.append("Traded volume in each window")
    inferred = ["Which side started each trade"] if trade_level else []
    inferred += [p.label for p in patterns]
    inferred.append("Whether large investors are involved")

    return EvidenceDetail(
        patterns=patterns,
        why=why,
        measured=measured,
        inferred=inferred,
        missing=missing,
        freshness=freshness,
        age_seconds=round(age, 1) if age is not None else None,
        as_of=as_of,
        source_reliability=reliability,
        source_reliability_reason=reason,
        trade_level_source=trade_level,
        has_baseline=has_baseline,
        supporting_detectors=len(supporting),
        opposing_detectors=len(opposing),
        agreeing_timeframes=agreeing,
        opposing_timeframes=against,
        notice=INFERENCE_NOTICE,
    )
