"""Historical execution simulator reusing M3.6 paper execution rules without look-ahead bias."""

from decimal import Decimal

from app.backtesting.schemas import HistoricalCandleInput
from app.paper_trading.enums import PaperOrderStatus, PaperOrderType
from app.paper_trading.execution import SimulatedFillResult, simulate_order_execution
from app.paper_trading.schemas import TransactionCostConfig
from app.risk.enums import OrderSide


def simulate_bar_execution(
    *,
    side: OrderSide,
    order_type: PaperOrderType,
    quantity: Decimal,
    bar: HistoricalCandleInput,
    limit_price: Decimal | None = None,
    stop_price: Decimal | None = None,
    available_fill_quantity: Decimal | None = None,
    cost_config: TransactionCostConfig | None = None,
) -> SimulatedFillResult:
    """
    Simulate execution on a future bar (open_time >= signal_timestamp).

    - MARKET: executes at `bar.open` with configured slippage & fees.
    - LIMIT: checks whether `bar.low <= limit_price` (BUY) or `bar.high >= limit_price` (SELL);
      executes at `min(bar.open, limit_price)` for BUY or `max(bar.open, limit_price)` for SELL.
    - STOP_LOSS: checks whether `bar.low <= stop_price` (SELL) or `bar.high >= stop_price` (BUY);
      if triggered, executes at `stop_price` (or `bar.open` if gapped past stop).
    """
    if order_type == PaperOrderType.MARKET:
        return simulate_order_execution(
            side=side,
            order_type=PaperOrderType.MARKET,
            quantity=quantity,
            reference_price=bar.open,
            available_fill_quantity=available_fill_quantity,
            cost_config=cost_config,
        )

    if order_type == PaperOrderType.LIMIT:
        if limit_price is None or limit_price <= 0:
            return simulate_order_execution(
                side=side,
                order_type=PaperOrderType.LIMIT,
                quantity=quantity,
                reference_price=bar.open,
                limit_price=limit_price,
                cost_config=cost_config,
            )
        if side == OrderSide.BUY and bar.low > limit_price:
            return SimulatedFillResult(
                status=PaperOrderStatus.PENDING_TRIGGER,
                filled_quantity=Decimal("0"),
                fill_price=None,
                slippage=Decimal("0"),
                fees=Decimal("0"),
                reason=f"Bar low {bar.low} stayed above BUY limit {limit_price}.",
            )
        if side == OrderSide.SELL and bar.high < limit_price:
            return SimulatedFillResult(
                status=PaperOrderStatus.PENDING_TRIGGER,
                filled_quantity=Decimal("0"),
                fill_price=None,
                slippage=Decimal("0"),
                fees=Decimal("0"),
                reason=f"Bar high {bar.high} stayed below SELL limit {limit_price}.",
            )
        ref = min(bar.open, limit_price) if side == OrderSide.BUY else max(bar.open, limit_price)
        return simulate_order_execution(
            side=side,
            order_type=PaperOrderType.LIMIT,
            quantity=quantity,
            reference_price=ref,
            limit_price=limit_price,
            available_fill_quantity=available_fill_quantity,
            cost_config=cost_config,
        )

    if order_type == PaperOrderType.STOP_LOSS:
        if stop_price is None or stop_price <= 0:
            return simulate_order_execution(
                side=side,
                order_type=PaperOrderType.STOP_LOSS,
                quantity=quantity,
                reference_price=bar.open,
                stop_price=stop_price,
                cost_config=cost_config,
            )
        if side == OrderSide.SELL and bar.low > stop_price:
            return SimulatedFillResult(
                status=PaperOrderStatus.PENDING_TRIGGER,
                filled_quantity=Decimal("0"),
                fill_price=None,
                slippage=Decimal("0"),
                fees=Decimal("0"),
                reason=f"Bar low {bar.low} did not trigger SELL stop {stop_price}.",
            )
        if side == OrderSide.BUY and bar.high < stop_price:
            return SimulatedFillResult(
                status=PaperOrderStatus.PENDING_TRIGGER,
                filled_quantity=Decimal("0"),
                fill_price=None,
                slippage=Decimal("0"),
                fees=Decimal("0"),
                reason=f"Bar high {bar.high} did not trigger BUY stop {stop_price}.",
            )
        ref = min(bar.open, stop_price) if side == OrderSide.SELL else max(bar.open, stop_price)
        return simulate_order_execution(
            side=side,
            order_type=PaperOrderType.STOP_LOSS,
            quantity=quantity,
            reference_price=ref,
            stop_price=stop_price,
            available_fill_quantity=available_fill_quantity,
            cost_config=cost_config,
        )

    return SimulatedFillResult(
        status=PaperOrderStatus.REJECTED,
        filled_quantity=Decimal("0"),
        fill_price=None,
        slippage=Decimal("0"),
        fees=Decimal("0"),
        reason=f"Unsupported order_type: {order_type}",
    )
