"""Explainable 0-100 quality scoring formula with hard-failure override."""

from app.market_data.quality.enums import QualityBand
from app.market_data.quality.schemas import QualityDimensionScores

DIMENSION_WEIGHTS: dict[str, float] = {
    "price_validity": 0.16,
    "quantity_validity": 0.12,
    "timestamp_validity": 0.14,
    "freshness": 0.12,
    "sequence_integrity": 0.10,
    "duplicate_rate": 0.08,
    "depth_consistency": 0.08,
    "candle_integrity": 0.08,
    "instrument_mapping": 0.06,
    "session_consistency": 0.06,
}


def classify_quality_band(score: float) -> QualityBand:
    """Map numeric 0-100 score to engineering quality band."""
    if score >= 95.0:
        return QualityBand.EXCELLENT
    if score >= 85.0:
        return QualityBand.GOOD
    if score >= 70.0:
        return QualityBand.ACCEPTABLE
    if score >= 50.0:
        return QualityBand.DEGRADED
    return QualityBand.INVALID


def compute_quality_score(
    dimensions: QualityDimensionScores,
    *,
    hard_failure: bool = False,
) -> tuple[float, QualityBand]:
    """Compute weighted 0-100 quality score; hard failures cap score <= 49 (INVALID)."""
    weighted = (
        dimensions.price_validity * DIMENSION_WEIGHTS["price_validity"]
        + dimensions.quantity_validity * DIMENSION_WEIGHTS["quantity_validity"]
        + dimensions.timestamp_validity * DIMENSION_WEIGHTS["timestamp_validity"]
        + dimensions.freshness * DIMENSION_WEIGHTS["freshness"]
        + dimensions.sequence_integrity * DIMENSION_WEIGHTS["sequence_integrity"]
        + dimensions.duplicate_rate * DIMENSION_WEIGHTS["duplicate_rate"]
        + dimensions.depth_consistency * DIMENSION_WEIGHTS["depth_consistency"]
        + dimensions.candle_integrity * DIMENSION_WEIGHTS["candle_integrity"]
        + dimensions.instrument_mapping * DIMENSION_WEIGHTS["instrument_mapping"]
        + dimensions.session_consistency * DIMENSION_WEIGHTS["session_consistency"]
    )
    score = round(max(0.0, min(100.0, weighted)), 2)
    if hard_failure and score >= 50.0:
        score = 49.0
    return score, classify_quality_band(score)
