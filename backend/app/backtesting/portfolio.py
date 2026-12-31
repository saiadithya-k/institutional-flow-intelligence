"""Deterministic backtest portfolio accounting."""



from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from app.risk.enums import OrderSide


def _q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


@dataclass
class BacktestPosition:
    symbol: str
    quantity: Decimal = Decimal("0")
    avg_entry_price: Decimal = Decimal("0")
    entry_bar_index: int = 0
    entry_timestamp: datetime | None = None
    regime_at_entry: str = "INSUFFICIENT_DATA"
    entry_fees: Decimal = Decimal("0")  # Not yet charged to a closed trade.


@dataclass
class BacktestPortfolio:
    initial_capital: Decimal
    cash: Decimal = field(init=False)
    positions: dict[str, BacktestPosition] = field(default_factory=dict)
    realized_pnl: Decimal = Decimal("0.0000")
    total_fees: Decimal = Decimal("0.0000")
    total_slippage: Decimal = Decimal("0.0000")
    peak_equity: Decimal = field(init=False)

    def __post_init__(self) -> None:
        self.cash = _q4(self.initial_capital)
        self.peak_equity = _q4(self.initial_capital)

    def market_value(self, latest_prices: dict[str, Decimal]) -> Decimal:
        mv = Decimal("0")
        for sym, pos in self.positions.items():
            if pos.quantity != 0:
                px = latest_prices.get(sym, pos.avg_entry_price)
                mv += pos.quantity * px
        return _q4(mv)

    def equity(self, latest_prices: dict[str, Decimal]) -> Decimal:
        eq = _q4(self.cash + self.market_value(latest_prices))
        if eq > self.peak_equity:
            self.peak_equity = eq
        return eq

    def drawdown_pct(self, latest_prices: dict[str, Decimal]) -> float:
        eq = self.equity(latest_prices)
        peak = max(self.peak_equity, eq, Decimal("1"))
        dd = max(Decimal("0"), (peak - eq) / peak)
        return float(dd.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))

    def apply_fill(
        self,
        *,
        symbol: str,
        side: OrderSide,
        quantity: Decimal,
        fill_price: Decimal,
        fees: Decimal,
        slippage: Decimal,
        bar_index: int,
        timestamp: datetime,
        regime: str,
    ) -> tuple[Decimal, int, str]:
        """Apply a simulated fill and return (realized_pnl, holding_bars, entry_regime)."""
        pos = self.positions.get(symbol)
        realized = Decimal("0.0000")
        holding_bars = 0
        entry_regime = regime

        if side == OrderSide.BUY:
            total_cost = _q4(quantity * fill_price + fees)
            if total_cost > self.cash:
                raise ValueError("Insufficient cash for simulated BUY fill.")
            self.cash = _q4(self.cash - total_cost)
            self.total_fees = _q4(self.total_fees + fees)
            self.total_slippage = _q4(self.total_slippage + slippage)
            if pos is None or pos.quantity == 0:
                self.positions[symbol] = BacktestPosition(
                    symbol=symbol,
                    quantity=quantity,
                    avg_entry_price=fill_price,
                    entry_bar_index=bar_index,
                    entry_timestamp=timestamp,
                    regime_at_entry=regime,
                    entry_fees=fees,
                )
            else:
                new_qty = pos.quantity + quantity
                pos.avg_entry_price = ((pos.quantity * pos.avg_entry_price) + (quantity * fill_price)) / new_qty
                pos.quantity = new_qty
                pos.entry_fees += fees
            return realized, holding_bars, entry_regime

        # SELL
        if pos is None or pos.quantity < quantity:
            raise ValueError("Insufficient position for simulated SELL fill.")
        proceeds = _q4(quantity * fill_price - fees)
        self.cash = _q4(self.cash + proceeds)
        self.total_fees = _q4(self.total_fees + fees)
        self.total_slippage = _q4(self.total_slippage + slippage)
        # The profit of a trade includes the fees of both sides, so a trade that only covers its price is a loss.
        entry_fees = pos.entry_fees * quantity / pos.quantity
        pos.entry_fees -= entry_fees
        realized = _q4((fill_price - pos.avg_entry_price) * quantity - fees - entry_fees)
        self.realized_pnl = _q4(self.realized_pnl + realized)
        holding_bars = max(0, bar_index - pos.entry_bar_index)
        entry_regime = pos.regime_at_entry
        pos.quantity = pos.quantity - quantity
        if pos.quantity == 0:
            del self.positions[symbol]
        return realized, holding_bars, entry_regime
