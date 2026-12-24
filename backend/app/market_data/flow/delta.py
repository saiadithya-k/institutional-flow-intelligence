"""Signed volume delta, trade-value delta, and accounting reconciliation checks."""

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass
class VolumeDeltaResult:
    """Reconciled volume and trade-value breakdown for an aggregation window."""

    total_count: int = 0
    buy_count: int = 0
    sell_count: int = 0
    unknown_count: int = 0
    total_quantity: Decimal = Decimal("0")
    classified_quantity: Decimal = Decimal("0")
    buy_quantity: Decimal = Decimal("0")
    sell_quantity: Decimal = Decimal("0")
    unknown_quantity: Decimal = Decimal("0")
    total_value: Decimal = Decimal("0")
    classified_value: Decimal = Decimal("0")
    buy_value: Decimal = Decimal("0")
    sell_value: Decimal = Decimal("0")
    unknown_value: Decimal = Decimal("0")
    volume_delta: Decimal = Decimal("0")
    trade_value_delta: Decimal = Decimal("0")
    reconciliation_warnings: list[str] = field(default_factory=list)


def compute_delta_and_reconcile(
    *,
    buy_count: int,
    sell_count: int,
    unknown_count: int,
    buy_quantity: Decimal,
    sell_quantity: Decimal,
    unknown_quantity: Decimal,
    buy_value: Decimal,
    sell_value: Decimal,
    unknown_value: Decimal,
) -> VolumeDeltaResult:
    """Compute signed deltas and verify count, quantity, and value reconciliation."""
    classified_count = buy_count + sell_count
    total_count = classified_count + unknown_count

    classified_qty = buy_quantity + sell_quantity
    total_qty = classified_qty + unknown_quantity

    classified_val = buy_value + sell_value
    total_val = classified_val + unknown_value

    vol_delta = buy_quantity - sell_quantity
    val_delta = buy_value - sell_value

    warnings: list[str] = []
    if buy_quantity < Decimal("0") or sell_quantity < Decimal("0") or unknown_quantity < Decimal("0"):
        warnings.append("Negative quantity encountered during delta reconciliation.")
    if classified_qty + unknown_quantity != total_qty:
        warnings.append("Quantity reconciliation mismatch.")
    if classified_val + unknown_value != total_val:
        warnings.append("Trade-value reconciliation mismatch.")

    return VolumeDeltaResult(
        total_count=total_count,
        buy_count=buy_count,
        sell_count=sell_count,
        unknown_count=unknown_count,
        total_quantity=total_qty,
        classified_quantity=classified_qty,
        buy_quantity=buy_quantity,
        sell_quantity=sell_quantity,
        unknown_quantity=unknown_quantity,
        total_value=total_val,
        classified_value=classified_val,
        buy_value=buy_value,
        sell_value=sell_value,
        unknown_value=unknown_value,
        volume_delta=vol_delta,
        trade_value_delta=val_delta,
        reconciliation_warnings=warnings,
    )
