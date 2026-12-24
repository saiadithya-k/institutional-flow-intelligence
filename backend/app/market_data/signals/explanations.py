"""Deterministic, evidence-backed signal explanation builder (no institutional identity claims)."""

from app.market_data.signals.enums import (
    SignalCategory,
    SignalDirection,
    SignalLifecycleStatus,
    SignalSeverity,
)


def build_signal_explanation(
    *,
    category: SignalCategory,
    entity_id: str,
    direction: SignalDirection,
    observed_value: float,
    threshold: float,
    previous_value: float | None,
    confidence: float,
    coverage: float,
    severity: SignalSeverity,
    severity_reason: str,
    lifecycle_status: SignalLifecycleStatus,
    confirmation_summary: str | None = None,
    context_summary: str | None = None,
) -> str:
    prev_txt = f", previous={previous_value:.1f}" if previous_value is not None else ""
    parts = [
        f"{category.value} triggered for {entity_id} (direction={direction.value}): "
        f"observed={observed_value:.2f} vs threshold={threshold:.2f}{prev_txt}.",
        f"Evidence confidence={confidence:.1f}/100, data coverage={coverage:.1f}%.",
    ]
    if confirmation_summary:
        parts.append(f"Confirmation: {confirmation_summary}.")
    if context_summary:
        parts.append(f"Context: {context_summary}.")
    parts.append(f"Severity={severity.value} ({severity_reason}); lifecycle={lifecycle_status.value}.")
    parts.append("Analytical observation only; does not establish institutional ownership or trade instructions.")
    return " ".join(parts)
