"""Directional volume imbalance, trade-value imbalance, and unknown-side ratio."""

from decimal import Decimal, ROUND_HALF_UP

_QUANT = Decimal("0.000001")


def compute_volume_imbalance(
    buy_quantity: Decimal,
    sell_quantity: Decimal,
) -> Decimal | None:
    """Compute (Buy - Sell) / (Buy + Sell) in [-1, +1]; returns None when denominator is 0."""
    denom = buy_quantity + sell_quantity
    if denom <= Decimal("0"):
        return None
    return ((buy_quantity - sell_quantity) / denom).quantize(_QUANT, rounding=ROUND_HALF_UP)


def compute_trade_value_imbalance(
    buy_value: Decimal,
    sell_value: Decimal,
) -> Decimal | None:
    """Compute (BuyValue - SellValue) / (BuyValue + SellValue); returns None when denominator is 0."""
    denom = buy_value + sell_value
    if denom <= Decimal("0"):
        return None
    return ((buy_value - sell_value) / denom).quantize(_QUANT, rounding=ROUND_HALF_UP)


def compute_unknown_ratio(
    unknown_quantity: Decimal,
    total_eligible_quantity: Decimal,
) -> Decimal | None:
    """Compute UnknownQuantity / TotalEligibleQuantity; returns None when total is 0."""
    if total_eligible_quantity <= Decimal("0"):
        return None
    return (unknown_quantity / total_eligible_quantity).quantize(_QUANT, rounding=ROUND_HALF_UP)
