"""Explainable confidence mapping (0-1) for Trade Flow Classification."""

from app.market_data.flow.enums import (
    AggressorSide,
    ClassificationMethod,
    ConfidenceCategory,
)


def compute_classification_confidence(
    *,
    aggressor_side: AggressorSide,
    method: ClassificationMethod,
    quote_age_seconds: float | None = None,
    is_zero_tick_continuation: bool = False,
) -> tuple[float, ConfidenceCategory]:
    """Map classification method and evidence quality to (score, ConfidenceCategory).

    Confidence measures strength of aggressor-side evidence ONLY — never institutional probability
    and never 1.0 for inferred classifications.
    """
    if aggressor_side == AggressorSide.UNKNOWN or method == ClassificationMethod.UNAVAILABLE:
        return 0.0, ConfidenceCategory.NONE

    if method == ClassificationMethod.EXPLICIT_PROVIDER_SIDE:
        return 0.95, ConfidenceCategory.HIGH

    if method == ClassificationMethod.COMBINED_INFERENCE:
        return 0.90, ConfidenceCategory.HIGH

    if method == ClassificationMethod.QUOTE_RULE:
        if quote_age_seconds is not None and quote_age_seconds <= 1.0:
            return 0.85, ConfidenceCategory.HIGH
        return 0.70, ConfidenceCategory.MEDIUM

    if method == ClassificationMethod.TICK_RULE:
        if is_zero_tick_continuation:
            return 0.45, ConfidenceCategory.LOW
        return 0.60, ConfidenceCategory.MEDIUM

    return 0.0, ConfidenceCategory.NONE
