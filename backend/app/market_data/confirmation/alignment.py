"""Deterministic event-time timeframe alignment with UTC & Asia/Kolkata session support."""

from datetime import datetime, timezone

from app.market_data.confirmation.enums import (
    TimeframeDirection,
    TimeframeEligibility,
)
from app.market_data.confirmation.schemas import (
    ConfirmationConfig,
    TimeframeScoreEvaluation,
)
from app.market_data.confirmation.timeframe_groups import (
    SUPPORTED_TIMEFRAMES,
    TIMEFRAME_SECONDS,
    TIMEFRAME_TO_GROUP,
)
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow_scoring.enums import ScoreStatus
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.quality.enums import MarketSessionState
from app.market_data.quality.session_validator import IndianMarketSessionValidator


def _to_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def align_timeframe_scores(
    *,
    scores: list[FlowStrengthScoreResult],
    evaluation_cutoff: datetime,
    config: ConfirmationConfig,
    session_validator: IndianMarketSessionValidator | None = None,
    previous_scores: dict[str, FlowStrengthScoreResult] | None = None,
) -> list[TimeframeScoreEvaluation]:
    """Align M2.3.4 scores deterministically to `evaluation_cutoff` without look-ahead."""
    cutoff_utc = _to_utc(evaluation_cutoff)
    validator = session_validator or IndianMarketSessionValidator()
    prev_map = previous_scores or {}

    by_tf: dict[str, list[FlowStrengthScoreResult]] = {tf: [] for tf in SUPPORTED_TIMEFRAMES}
    for s in scores:
        tf = s.timeframe.strip().lower()
        if tf in by_tf:
            by_tf[tf].append(s)

    evaluations: list[TimeframeScoreEvaluation] = []
    for tf in SUPPORTED_TIMEFRAMES:
        grp = TIMEFRAME_TO_GROUP[tf]
        tf_scores = by_tf[tf]
        if not tf_scores:
            evaluations.append(
                TimeframeScoreEvaluation(
                    timeframe=tf,
                    group=grp,
                    eligibility=TimeframeEligibility.MISSING,
                    direction=TimeframeDirection.UNKNOWN,
                    reason_codes=["MISSING_TIMEFRAME_SCORE"],
                )
            )
            continue

        # Filter out future look-ahead scores
        non_future = [s for s in tf_scores if _to_utc(s.window_end) <= cutoff_utc]
        if not non_future:
            evaluations.append(
                TimeframeScoreEvaluation(
                    timeframe=tf,
                    group=grp,
                    eligibility=TimeframeEligibility.FUTURE_LOOKAHEAD,
                    direction=TimeframeDirection.UNKNOWN,
                    reason_codes=["FUTURE_OBSERVATION_REJECTED"],
                )
            )
            continue

        # Deterministically select latest observation ending <= cutoff (handles late-arriving scores)
        latest = max(non_future, key=lambda s: (_to_utc(s.window_end), _to_utc(s.scored_at)))
        w_start = _to_utc(latest.window_start)
        w_end = _to_utc(latest.window_end)

        cap = get_provider_trade_capability(latest.provider_code)
        if (
            (cap is not None and not cap.trade_level_supported)
            or latest.score_status == ScoreStatus.UNSUPPORTED_PROVIDER
        ):
            evaluations.append(
                TimeframeScoreEvaluation(
                    timeframe=tf,
                    group=grp,
                    eligibility=TimeframeEligibility.UNSUPPORTED,
                    direction=TimeframeDirection.UNKNOWN,
                    score_id=latest.score_id,
                    score_status=latest.score_status,
                    window_start=w_start,
                    window_end=w_end,
                    reason_codes=["UNSUPPORTED_PROVIDER_CAPABILITY"],
                )
            )
            continue

        if latest.score_status == ScoreStatus.INVALID:
            evaluations.append(
                TimeframeScoreEvaluation(
                    timeframe=tf,
                    group=grp,
                    eligibility=TimeframeEligibility.INVALID,
                    direction=TimeframeDirection.UNKNOWN,
                    score_id=latest.score_id,
                    score_status=latest.score_status,
                    window_start=w_start,
                    window_end=w_end,
                    buying_strength=latest.buying_strength,
                    selling_strength=latest.selling_strength,
                    net_directional_bias=latest.net_directional_bias,
                    evidence_confidence=latest.evidence_confidence,
                    reason_codes=["INVALID_SCORE_STATUS"],
                )
            )
            continue

        if latest.score_status == ScoreStatus.REBUILDING:
            evaluations.append(
                TimeframeScoreEvaluation(
                    timeframe=tf,
                    group=grp,
                    eligibility=TimeframeEligibility.REBUILDING,
                    direction=TimeframeDirection.UNKNOWN,
                    score_id=latest.score_id,
                    score_status=latest.score_status,
                    window_start=w_start,
                    window_end=w_end,
                    reason_codes=["REBUILDING_SCORE_STATUS"],
                )
            )
            continue

        if latest.score_status == ScoreStatus.INSUFFICIENT_DATA:
            evaluations.append(
                TimeframeScoreEvaluation(
                    timeframe=tf,
                    group=grp,
                    eligibility=TimeframeEligibility.MISSING,
                    direction=TimeframeDirection.UNKNOWN,
                    score_id=latest.score_id,
                    score_status=latest.score_status,
                    window_start=w_start,
                    window_end=w_end,
                    reason_codes=["INSUFFICIENT_DATA_SCORE"],
                )
            )
            continue

        # Indian market Asia/Kolkata session boundary check
        if latest.market == "INDIA" or latest.exchange in ("NSE", "BSE"):
            seg = f"{latest.exchange}_EQ" if latest.exchange in ("NSE", "BSE") else "NSE_EQ"
            sess_state, sess_reason = validator.get_session_state(
                segment=seg,
                timestamp_utc=w_end,
                require_verified_calendar=config.require_verified_indian_calendar,
            )
            if sess_state in (
                MarketSessionState.HOLIDAY,
                MarketSessionState.CLOSED,
                MarketSessionState.UNKNOWN,
            ):
                evaluations.append(
                    TimeframeScoreEvaluation(
                        timeframe=tf,
                        group=grp,
                        eligibility=TimeframeEligibility.SESSION_CLOSED_OR_HOLIDAY,
                        direction=TimeframeDirection.UNKNOWN,
                        score_id=latest.score_id,
                        score_status=latest.score_status,
                        window_start=w_start,
                        window_end=w_end,
                        reason_codes=[f"SESSION_{sess_state.value}", sess_reason],
                    )
                )
                continue

        # Window span compatibility check (reject non-matching duration unless PROVISIONAL)
        span_sec = (w_end - w_start).total_seconds()
        expected_sec = TIMEFRAME_SECONDS[tf]
        if span_sec <= 0 or (
            latest.score_status != ScoreStatus.PROVISIONAL and abs(span_sec - expected_sec) > expected_sec * 0.5
        ):
            evaluations.append(
                TimeframeScoreEvaluation(
                    timeframe=tf,
                    group=grp,
                    eligibility=TimeframeEligibility.INCOMPATIBLE_WINDOW,
                    direction=TimeframeDirection.UNKNOWN,
                    score_id=latest.score_id,
                    score_status=latest.score_status,
                    window_start=w_start,
                    window_end=w_end,
                    reason_codes=["INCOMPATIBLE_WINDOW_SPAN"],
                )
            )
            continue

        # Per-timeframe staleness check
        age_sec = (cutoff_utc - w_end).total_seconds()
        max_age = config.max_age_seconds.get(tf, expected_sec * 2)
        if latest.score_status == ScoreStatus.STALE or age_sec > max_age:
            evaluations.append(
                TimeframeScoreEvaluation(
                    timeframe=tf,
                    group=grp,
                    eligibility=TimeframeEligibility.STALE,
                    direction=TimeframeDirection.UNKNOWN,
                    score_id=latest.score_id,
                    score_status=latest.score_status,
                    window_start=w_start,
                    window_end=w_end,
                    buying_strength=latest.buying_strength,
                    selling_strength=latest.selling_strength,
                    net_directional_bias=latest.net_directional_bias,
                    evidence_confidence=latest.evidence_confidence,
                    reason_codes=["STALE_TIMEFRAME_SCORE"],
                )
            )
            continue

        prev = prev_map.get(tf)
        evaluations.append(
            TimeframeScoreEvaluation(
                timeframe=tf,
                group=grp,
                eligibility=TimeframeEligibility.ELIGIBLE,
                score_id=latest.score_id,
                score_status=latest.score_status,
                window_start=w_start,
                window_end=w_end,
                buying_strength=latest.buying_strength,
                selling_strength=latest.selling_strength,
                activity_intensity=latest.activity_intensity,
                evidence_confidence=latest.evidence_confidence,
                net_directional_bias=latest.net_directional_bias,
                data_coverage=latest.data_coverage,
                previous_net_bias=prev.net_directional_bias if prev else latest.previous_net_bias,
                previous_confidence=prev.evidence_confidence if prev else None,
                reason_codes=list(latest.reason_codes),
            )
        )

    return evaluations
