"""Explicit cross-timeframe and internal conflict detection."""

from app.market_data.confirmation.enums import (
    ConflictSeverity,
    ConflictType,
    TimeframeDirection,
    TimeframeEligibility,
    TimeframeGroup,
)
from app.market_data.confirmation.schemas import (
    ConfirmationConfig,
    ConflictRecord,
    TimeframeGroupBias,
    TimeframeScoreEvaluation,
)


def detect_conflicts(
    *,
    evaluations: list[TimeframeScoreEvaluation],
    short_bias: TimeframeGroupBias,
    medium_bias: TimeframeGroupBias,
    long_bias: TimeframeGroupBias,
    config: ConfirmationConfig,
) -> list[ConflictRecord]:
    """Detect directional, confidence, activity-neutral, and stale/invalid conflicts."""
    conflicts: list[ConflictRecord] = []

    # 1. Short-term BUY vs Long-term SELL
    if short_bias.direction == TimeframeDirection.BUY and long_bias.direction == TimeframeDirection.SELL:
        conflicts.append(
            ConflictRecord(
                conflict_type=ConflictType.SHORT_BUY_VS_LONG_SELL,
                severity=ConflictSeverity.SEVERE,
                affected_timeframes=["1m", "5m", "4h", "1d"],
                conflicting_score_ids=short_bias.contributing_score_ids + long_bias.contributing_score_ids,
                reason_codes=["SHORT_BUY_LONG_SELL_DIVERGENCE"],
                confidence_impact=25.0,
                description="Short-term timeframes show buying pressure while long-term timeframes show selling pressure.",
            )
        )

    # 2. Short-term SELL vs Long-term BUY
    if short_bias.direction == TimeframeDirection.SELL and long_bias.direction == TimeframeDirection.BUY:
        conflicts.append(
            ConflictRecord(
                conflict_type=ConflictType.SHORT_SELL_VS_LONG_BUY,
                severity=ConflictSeverity.SEVERE,
                affected_timeframes=["1m", "5m", "4h", "1d"],
                conflicting_score_ids=short_bias.contributing_score_ids + long_bias.contributing_score_ids,
                reason_codes=["SHORT_SELL_LONG_BUY_DIVERGENCE"],
                confidence_impact=25.0,
                description="Short-term timeframes show selling pressure while long-term timeframes show buying pressure.",
            )
        )

    eligible = [e for e in evaluations if e.eligibility == TimeframeEligibility.ELIGIBLE]
    by_tf = {e.timeframe: e for e in eligible}

    # 3. Isolated 1m spike with no higher-timeframe directional support
    e_1m = by_tf.get("1m")
    higher_dirs = {
        e.direction
        for tf, e in by_tf.items()
        if tf != "1m" and e.direction in (TimeframeDirection.BUY, TimeframeDirection.SELL)
    }
    if e_1m and e_1m.direction in (TimeframeDirection.BUY, TimeframeDirection.SELL) and e_1m.direction not in higher_dirs:
        if len(eligible) >= 2:
            conflicts.append(
                ConflictRecord(
                    conflict_type=ConflictType.ISOLATED_1M_SPIKE,
                    severity=ConflictSeverity.MODERATE,
                    affected_timeframes=["1m"],
                    conflicting_score_ids=[str(e_1m.score_id)] if e_1m.score_id else [],
                    reason_codes=["ISOLATED_1M_DIRECTION"],
                    confidence_impact=12.0,
                    description="1m directional pressure lacks higher-timeframe confirmation.",
                )
            )

    # 4. Strength increase with declining confidence
    for e in eligible:
        if (
            e.previous_net_bias is not None
            and e.net_directional_bias is not None
            and e.previous_confidence is not None
            and e.evidence_confidence is not None
            and abs(e.net_directional_bias) > abs(e.previous_net_bias) + 10.0
            and e.evidence_confidence < e.previous_confidence - 10.0
        ):
            conflicts.append(
                ConflictRecord(
                    conflict_type=ConflictType.STRENGTH_UP_CONFIDENCE_DOWN,
                    severity=ConflictSeverity.MODERATE,
                    affected_timeframes=[e.timeframe],
                    conflicting_score_ids=[str(e.score_id)] if e.score_id else [],
                    reason_codes=["STRENGTH_UP_CONFIDENCE_DOWN"],
                    confidence_impact=10.0,
                    description=f"{e.timeframe} directional bias strengthened while evidence confidence declined.",
                )
            )

    # 5. High activity intensity with neutral direction
    high_act_neutral = [
        e
        for e in eligible
        if e.direction == TimeframeDirection.NEUTRAL
        and (e.activity_intensity or 0.0) >= config.high_activity_threshold
    ]
    if high_act_neutral:
        conflicts.append(
            ConflictRecord(
                conflict_type=ConflictType.HIGH_ACTIVITY_NEUTRAL_DIRECTION,
                severity=ConflictSeverity.LOW,
                affected_timeframes=[e.timeframe for e in high_act_neutral],
                conflicting_score_ids=[str(e.score_id) for e in high_act_neutral if e.score_id],
                reason_codes=["HIGH_ACTIVITY_NEUTRAL_BIAS"],
                confidence_impact=5.0,
                description="High market activity intensity observed with balanced/neutral directional bias.",
            )
        )

    # 6. Large directional bias on stale or invalid score
    bad_high_bias = [
        e
        for e in evaluations
        if e.eligibility in (TimeframeEligibility.STALE, TimeframeEligibility.INVALID)
        and e.net_directional_bias is not None
        and abs(e.net_directional_bias) >= config.direction_net_bias_threshold
    ]
    if bad_high_bias:
        conflicts.append(
            ConflictRecord(
                conflict_type=ConflictType.INVALID_OR_STALE_HIGH_BIAS,
                severity=ConflictSeverity.SEVERE,
                affected_timeframes=[e.timeframe for e in bad_high_bias],
                conflicting_score_ids=[str(e.score_id) for e in bad_high_bias if e.score_id],
                reason_codes=["STALE_OR_INVALID_HIGH_BIAS"],
                confidence_impact=20.0,
                description="Large directional bias observed on stale or invalid timeframe score; excluded from confirmation.",
            )
        )

    # 7. Contradictory BUY and SELL within eligible timeframes
    has_buy = any(e.direction == TimeframeDirection.BUY for e in eligible)
    has_sell = any(e.direction == TimeframeDirection.SELL for e in eligible)
    if has_buy and has_sell and not any(
        c.conflict_type in (ConflictType.SHORT_BUY_VS_LONG_SELL, ConflictType.SHORT_SELL_VS_LONG_BUY)
        for c in conflicts
    ):
        conflicts.append(
            ConflictRecord(
                conflict_type=ConflictType.CONTRADICTORY_TIMEFRAMES,
                severity=ConflictSeverity.MODERATE,
                affected_timeframes=[
                    e.timeframe
                    for e in eligible
                    if e.direction in (TimeframeDirection.BUY, TimeframeDirection.SELL)
                ],
                reason_codes=["MIXED_BUY_SELL_TIMEFRAMES"],
                confidence_impact=15.0,
                description="Eligible timeframes exhibit opposing BUY and SELL directional classifications.",
            )
        )

    return conflicts
