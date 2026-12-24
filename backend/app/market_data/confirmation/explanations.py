"""Deterministic explanation builder for M2.3.5 Multi-Timeframe Confirmation."""

from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    TimeframeDirection,
)
from app.market_data.confirmation.schemas import (
    ConflictRecord,
    TimeframeGroupBias,
)


def build_confirmation_explanation(
    *,
    category: ConfirmationCategory,
    overall_direction: TimeframeDirection,
    buy_strength: float,
    sell_strength: float,
    overall_strength: float,
    confidence: float,
    eligible_count: int,
    missing_count: int,
    unsupported_count: int,
    short_bias: TimeframeGroupBias,
    medium_bias: TimeframeGroupBias,
    long_bias: TimeframeGroupBias,
    conflicts: list[ConflictRecord],
    applied_caps: list[str],
) -> str:
    """Build deterministic explanation without institutional identity claims or price guarantees."""
    if category == ConfirmationCategory.UNSUPPORTED_PROVIDER:
        return (
            "Execution-flow multi-timeframe confirmation is unavailable because the provider "
            "does not support genuine trade-level execution observations."
        )
    if category in (ConfirmationCategory.INVALID, ConfirmationCategory.STALE):
        return (
            f"Confirmation status is {category.value} across {eligible_count} eligible timeframe(s); "
            f"evidence confidence is capped at {confidence:.1f}/100."
        )
    if category == ConfirmationCategory.INSUFFICIENT_DATA:
        return (
            f"Insufficient aligned timeframe data ({eligible_count} eligible, {missing_count} missing, "
            f"{unsupported_count} unsupported) to establish multi-timeframe confirmation."
        )

    parts = [
        f"Confirmation category is {category.value} ({overall_direction.value}) with "
        f"overall strength {overall_strength:.1f}/100 (buying {buy_strength:.1f}, selling {sell_strength:.1f}) "
        f"across {eligible_count} eligible timeframe(s) ({missing_count} missing).",
        f"Horizon biases — Short-term: {short_bias.direction.value}, "
        f"Medium-term: {medium_bias.direction.value}, Long-term: {long_bias.direction.value}.",
    ]
    if conflicts:
        c_types = ", ".join(c.conflict_type.value for c in conflicts)
        parts.append(f"Detected conflict(s): {c_types}.")
    conf_txt = f"Evidence confidence is {confidence:.1f}/100"
    if applied_caps:
        conf_txt += f" (caps: {', '.join(applied_caps)})"
    parts.append(conf_txt + ".")
    parts.append(
        "Note: Multi-timeframe confirmation reflects agreement in observed market-flow metrics "
        "and does not prove institutional participation or predict guaranteed price movement."
    )
    return " ".join(parts)
