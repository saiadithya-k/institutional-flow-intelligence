"""Simulated order execution rules for Market, Limit, and Stop-Loss paper orders."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from app.paper_trading.enums import PaperOrderStatus, PaperOrderType
from app.paper_trading.schemas import TransactionCostConfig
from app.risk.enums import OrderSide


def _q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _q6(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class SimulatedFillResult:
    status: PaperOrderStatus
    filled_quantity: Decimal
    fill_price: Decimal | None
    slippage: Decimal
    fees: Decimal
    reason: str | None = None


def simulate_order_execution(
    *,
    side: OrderSide,
    order_type: PaperOrderType,
    quantity: Decimal,
    reference_price: Decimal,
    limit_price: Decimal | None = None,
    stop_price: Decimal | None = None,
    available_fill_quantity: Decimal | None = None,
    cost_config: TransactionCostConfig | None = None,
) -> SimulatedFillResult:
    """Simulate execution for MARKET, LIMIT, and STOP_LOSS orders using validated reference data."""
    cfg = cost_config or TransactionCostConfig()

    if order_type == PaperOrderType.LIMIT:
        if limit_price is None or limit_price <= 0:
            return SimulatedFillResult(
                status=PaperOrderStatus.REJECTED,
                filled_quantity=Decimal("0"),
                fill_price=None,
                slippage=Decimal("0"),
                fees=Decimal("0"),
                reason="LIMIT order requires positive limit_price.",
            )
        if side == OrderSide.BUY and reference_price > limit_price:
            return SimulatedFillResult(
                status=PaperOrderStatus.PENDING_TRIGGER,
                filled_quantity=Decimal("0"),
                fill_price=None,
                slippage=Decimal("0"),
                fees=Decimal("0"),
                reason=f"Reference price {reference_price} exceeds BUY limit {limit_price}.",
            )
        if side == OrderSide.SELL and reference_price < limit_price:
            return SimulatedFillResult(
                status=PaperOrderStatus.PENDING_TRIGGER,
                filled_quantity=Decimal("0"),
                fill_price=None,
                slippage=Decimal("0"),
                fees=Decimal("0"),
                reason=f"Reference price {reference_price} is below SELL limit {limit_price}.",
            )

    if order_type == PaperOrderType.STOP_LOSS:
        if stop_price is None or stop_price <= 0:
            return SimulatedFillResult(
                status=PaperOrderStatus.REJECTED,
                filled_quantity=Decimal("0"),
                fill_price=None,
                slippage=Decimal("0"),
                fees=Decimal("0"),
                reason="STOP_LOSS order requires positive stop_price.",
            )
        if side == OrderSide.SELL and reference_price > stop_price:
            return SimulatedFillResult(
                status=PaperOrderStatus.PENDING_TRIGGER,
                filled_quantity=Decimal("0"),
                fill_price=None,
                slippage=Decimal("0"),
                fees=Decimal("0"),
                reason=f"Reference price {reference_price} has not triggered SELL stop {stop_price}.",
            )
        if side == OrderSide.BUY and reference_price < stop_price:
            return SimulatedFillResult(
                status=PaperOrderStatus.PENDING_TRIGGER,
                filled_quantity=Decimal("0"),
                fill_price=None,
                slippage=Decimal("0"),
                fees=Decimal("0"),
                reason=f"Reference price {reference_price} has not triggered BUY stop {stop_price}.",
            )

    fill_qty = quantity
    if available_fill_quantity is not None and available_fill_quantity < quantity:
        fill_qty = available_fill_quantity
        status = PaperOrderStatus.PARTIALLY_FILLED
    else:
        status = PaperOrderStatus.FILLED

    slip_factor = cfg.slippage_bps / Decimal("10000")
    slip_per_unit = _q6(reference_price * slip_factor)
    if side == OrderSide.BUY:
        fill_price = _q6(reference_price + slip_per_unit)
    else:
        fill_price = _q6(max(Decimal("0.0001"), reference_price - slip_per_unit))

    # For LIMIT orders, clamp simulated fill price so it does not violate limit_price
    if order_type == PaperOrderType.LIMIT and limit_price is not None:
        if side == OrderSide.BUY:
            fill_price = min(fill_price, limit_price)
        else:
            fill_price = max(fill_price, limit_price)

    total_slippage = _q4(abs(fill_price - reference_price) * fill_qty)
    notional = fill_price * fill_qty
    fees = max(cfg.min_fee, _q4(notional * (cfg.fee_bps / Decimal("10000"))))

    return SimulatedFillResult(
        status=status,
        filled_quantity=fill_qty,
        fill_price=fill_price,
        slippage=total_slippage,
        fees=fees,
        reason=None,
    )
