"""Agreement calculation across eligible aligned timeframes (never counts missing/unsupported)."""

from app.market_data.confirmation.enums import (
    TimeframeDirection,
    TimeframeEligibility,
)
from app.market_data.confirmation.schemas import TimeframeScoreEvaluation


def compute_agreement_metrics(
    evaluations: list[TimeframeScoreEvaluation],
) -> dict[str, float | int]:
    """Compute BUY_AGREEMENT and SELL_AGREEMENT (%) using eligible aligned timeframes only.

    Policy: Eligible NEUTRAL and CONFLICTED timeframes participate in the eligible denominator
    so a 1-BUY + 3-NEUTRAL picture yields 25% BUY agreement rather than 100%.
    MISSING and UNSUPPORTED timeframes are strictly excluded from the denominator.
    """
    eligible = [e for e in evaluations if e.eligibility == TimeframeEligibility.ELIGIBLE]
    buy_cnt = sum(1 for e in eligible if e.direction == TimeframeDirection.BUY)
    sell_cnt = sum(1 for e in eligible if e.direction == TimeframeDirection.SELL)
    neutral_cnt = sum(1 for e in eligible if e.direction == TimeframeDirection.NEUTRAL)
    conflicted_cnt = sum(1 for e in eligible if e.direction == TimeframeDirection.CONFLICTED)
    missing_cnt = sum(1 for e in evaluations if e.eligibility == TimeframeEligibility.MISSING)
    unsupported_cnt = sum(1 for e in evaluations if e.eligibility == TimeframeEligibility.UNSUPPORTED)

    denom = len(eligible)
    buy_pct = round((buy_cnt / denom) * 100.0, 2) if denom > 0 else 0.0
    sell_pct = round((sell_cnt / denom) * 100.0, 2) if denom > 0 else 0.0

    return {
        "eligible_count": denom,
        "buy_count": buy_cnt,
        "sell_count": sell_cnt,
        "neutral_count": neutral_cnt,
        "conflicted_count": conflicted_cnt,
        "missing_count": missing_cnt,
        "unsupported_count": unsupported_cnt,
        "buy_agreement_pct": buy_pct,
        "sell_agreement_pct": sell_pct,
    }
