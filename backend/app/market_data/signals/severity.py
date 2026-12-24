"""Deterministic signal severity calculation (separate from evidence confidence)."""

from app.market_data.signals.enums import SignalSeverity
from app.market_data.signals.schemas import SignalRuleDefinition

_ORDER = [
    SignalSeverity.INFO,
    SignalSeverity.LOW,
    SignalSeverity.MEDIUM,
    SignalSeverity.HIGH,
    SignalSeverity.CRITICAL,
]


def compute_signal_severity(
    *,
    rule: SignalRuleDefinition,
    observed_value: float,
    confidence: float,
    coverage: float,
    confirmation_strength: float | None = None,
    trigger_count: int = 1,
) -> tuple[SignalSeverity, str]:
    """Compute severity from strength, confidence, coverage, confirmation, and persistence.

    CRITICAL is never assigned solely from a high raw flow score; it requires strong confidence
    (>= 75), strong coverage (>= 75), and either strong confirmation (>= 70) or persistence (>= 3).
    """
    idx = _ORDER.index(rule.base_severity)
    reasons = [f"base={rule.base_severity.value}"]

    if (
        observed_value >= max(rule.metric_threshold + 15.0, 85.0)
        and confidence >= 75.0
        and coverage >= 75.0
        and ((confirmation_strength is not None and confirmation_strength >= 70.0) or trigger_count >= 3)
    ):
        idx = max(idx, _ORDER.index(SignalSeverity.CRITICAL))
        reasons.append("escalated_to_CRITICAL_by_strength_confidence_coverage_and_confirmation")
    elif observed_value >= rule.metric_threshold + 10.0 and confidence >= 65.0 and coverage >= 60.0:
        idx = max(idx, _ORDER.index(SignalSeverity.HIGH))
        reasons.append("elevated_by_strength_and_confidence")
    elif confidence < 45.0 and rule.base_severity in (SignalSeverity.HIGH, SignalSeverity.CRITICAL):
        idx = min(idx, _ORDER.index(SignalSeverity.MEDIUM))
        reasons.append("capped_due_to_moderate_low_confidence")

    return _ORDER[idx], "; ".join(reasons)
