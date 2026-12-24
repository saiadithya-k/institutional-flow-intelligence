"""Deterministic institutional-flow backtesting simulation engine (zero look-ahead bias)."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.backtesting.enums import (
    BacktestRunStatus,
    MarketRegimeLabel,
    PositionSizingMethod,
    SignalDirection,
)
from app.backtesting.execution_simulator import simulate_bar_execution
from app.backtesting.metrics import compute_performance_metrics
from app.backtesting.portfolio import BacktestPortfolio
from app.backtesting.regimes import classify_regime_at_bar, compute_regime_grouped_performance
from app.backtesting.schemas import (
    BacktestConfigRequest,
    BacktestPerformanceMetrics,
    HistoricalCandleInput,
    HistoricalSignalInput,
    RegimePerformanceGroup,
    SignalEvaluationSummary,
)
from app.backtesting.signal_evaluation import evaluate_institutional_signals
from app.backtesting.validation import ValidatedHistoricalDataset
from app.paper_trading.enums import PaperOrderStatus, PaperOrderType
from app.risk.enums import OrderSide


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _q6(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


@dataclass
class BacktestExecutionOutput:
    status: BacktestRunStatus
    data_coverage_pct: float
    warnings: list[str]
    trades: list[dict[str, Any]]
    equity_curve: list[dict[str, Any]]
    regime_observations: list[dict[str, Any]]
    signal_evaluations: list[dict[str, Any]]
    performance: BacktestPerformanceMetrics
    regime_breakdown: list[RegimePerformanceGroup]
    signal_summary: SignalEvaluationSummary


def run_deterministic_backtest(
    *,
    config: BacktestConfigRequest,
    dataset: ValidatedHistoricalDataset,
) -> BacktestExecutionOutput:
    """Execute a deterministic, reproducible backtest over validated historical data."""
    portfolio = BacktestPortfolio(initial_capital=config.initial_capital)
    trades_log: list[dict[str, Any]] = []
    closed_trades: list[dict[str, Any]] = []
    filled_trades: list[dict[str, Any]] = []
    equity_curve: list[dict[str, Any]] = []
    regime_obs: list[dict[str, Any]] = []
    regimes_by_sym_ts: dict[tuple[str, datetime], str] = {}

    # Build unified chronological bar timeline across all symbols
    all_bars: list[tuple[datetime, str, int, HistoricalCandleInput]] = []
    for sym in sorted(dataset.candles_by_symbol.keys()):
        bars = dataset.candles_by_symbol[sym]
        for idx, b in enumerate(bars):
            all_bars.append((_utc(b.open_time), sym, idx, b))
    all_bars.sort(key=lambda x: (x[0], x[1]))

    latest_prices: dict[str, Decimal] = {}
    consumed_signals: set[tuple[str, datetime]] = set()

    for _, sym, idx, bar in all_bars:
        bars_for_sym = dataset.candles_by_symbol[sym]
        bar_open_utc = _utc(bar.open_time)
        bar_close_utc = _utc(bar.close_time)

        # Point-in-time regime before/at current bar close using ONLY bars[:idx+1]
        # Note: prior-bar regime (bars[:idx]) is used at bar open for entry decisions so no same-bar close leaks!
        prior_regime, _, _ = classify_regime_at_bar(bars_for_sym[:idx], config.regime_config)

        # 1. Check time-based or bearish-signal exit at bar OPEN
        pos = portfolio.positions.get(sym)
        if pos is not None and pos.quantity > 0:
            bearish_exit = any(
                _utc(s.signal_timestamp) <= bar_open_utc
                and s.direction == SignalDirection.BEARISH
                and s.strength_score >= config.entry_strength_threshold
                and (sym, _utc(s.signal_timestamp)) not in consumed_signals
                for s in dataset.signals_by_symbol.get(sym, [])
            )
            held_bars = idx - pos.entry_bar_index
            if bearish_exit or held_bars >= config.exit_after_bars:
                sim = simulate_bar_execution(
                    side=OrderSide.SELL,
                    order_type=PaperOrderType.MARKET,
                    quantity=pos.quantity,
                    bar=bar,
                    cost_config=config.cost_config,
                )
                if sim.fill_price is not None and sim.filled_quantity > 0:
                    realized, h_bars, entry_reg = portfolio.apply_fill(
                        symbol=sym,
                        side=OrderSide.SELL,
                        quantity=sim.filled_quantity,
                        fill_price=sim.fill_price,
                        fees=sim.fees,
                        slippage=sim.slippage,
                        bar_index=idx,
                        timestamp=bar_open_utc,
                        regime=prior_regime.value,
                    )
                    rec = {
                        "symbol": sym,
                        "side": OrderSide.SELL.value,
                        "order_type": PaperOrderType.MARKET.value,
                        "status": sim.status.value,
                        "quantity": sim.filled_quantity,
                        "signal_timestamp": bar_open_utc,
                        "execution_timestamp": bar_open_utc,
                        "reference_price": bar.open,
                        "fill_price": sim.fill_price,
                        "fees": sim.fees,
                        "slippage": sim.slippage,
                        "realized_pnl": realized,
                        "holding_bars": h_bars,
                        "regime_at_entry": entry_reg,
                        "rejection_reason": None,
                    }
                    trades_log.append(rec)
                    filled_trades.append(rec)
                    closed_trades.append(rec)

        # 2. Check eligible BULLISH entry signals generated strictly BEFORE or AT bar.open_time
        for sig in dataset.signals_by_symbol.get(sym, []):
            sig_ts = _utc(sig.signal_timestamp)
            if sig_ts > bar_open_utc:
                continue
            if (sym, sig_ts) in consumed_signals:
                continue
            consumed_signals.add((sym, sig_ts))
            if sig.direction != SignalDirection.BULLISH or sig.strength_score < config.entry_strength_threshold:
                continue

            if config.position_sizing_method == PositionSizingMethod.FIXED_QUANTITY:
                qty = config.fixed_quantity
            else:
                cur_eq = portfolio.equity(latest_prices)
                budget = cur_eq * config.position_size_pct
                qty = _q6(budget / bar.open) if bar.open > 0 else Decimal("0")

            if qty <= 0:
                continue

            sim = simulate_bar_execution(
                side=OrderSide.BUY,
                order_type=sig.order_type,
                quantity=qty,
                bar=bar,
                limit_price=sig.limit_price,
                stop_price=sig.stop_price,
                available_fill_quantity=sig.available_fill_quantity,
                cost_config=config.cost_config,
            )
            if sim.status in {PaperOrderStatus.REJECTED, PaperOrderStatus.PENDING_TRIGGER} or sim.fill_price is None:
                trades_log.append(
                    {
                        "symbol": sym,
                        "side": OrderSide.BUY.value,
                        "order_type": sig.order_type.value,
                        "status": sim.status.value,
                        "quantity": qty,
                        "signal_timestamp": sig_ts,
                        "execution_timestamp": bar_open_utc,
                        "reference_price": bar.open,
                        "fill_price": None,
                        "fees": Decimal("0"),
                        "slippage": Decimal("0"),
                        "realized_pnl": Decimal("0"),
                        "holding_bars": 0,
                        "regime_at_entry": prior_regime.value,
                        "rejection_reason": sim.reason,
                    }
                )
                continue

            est_cost = sim.filled_quantity * sim.fill_price + sim.fees
            if est_cost > portfolio.cash:
                trades_log.append(
                    {
                        "symbol": sym,
                        "side": OrderSide.BUY.value,
                        "order_type": sig.order_type.value,
                        "status": PaperOrderStatus.REJECTED.value,
                        "quantity": sim.filled_quantity,
                        "signal_timestamp": sig_ts,
                        "execution_timestamp": bar_open_utc,
                        "reference_price": bar.open,
                        "fill_price": None,
                        "fees": Decimal("0"),
                        "slippage": Decimal("0"),
                        "realized_pnl": Decimal("0"),
                        "holding_bars": 0,
                        "regime_at_entry": prior_regime.value,
                        "rejection_reason": "Insufficient backtest virtual cash.",
                    }
                )
                continue

            realized, h_bars, entry_reg = portfolio.apply_fill(
                symbol=sym,
                side=OrderSide.BUY,
                quantity=sim.filled_quantity,
                fill_price=sim.fill_price,
                fees=sim.fees,
                slippage=sim.slippage,
                bar_index=idx,
                timestamp=bar_open_utc,
                regime=prior_regime.value,
            )
            rec = {
                "symbol": sym,
                "side": OrderSide.BUY.value,
                "order_type": sig.order_type.value,
                "status": sim.status.value,
                "quantity": sim.filled_quantity,
                "signal_timestamp": sig_ts,
                "execution_timestamp": bar_open_utc,
                "reference_price": bar.open,
                "fill_price": sim.fill_price,
                "fees": sim.fees,
                "slippage": sim.slippage,
                "realized_pnl": realized,
                "holding_bars": h_bars,
                "regime_at_entry": entry_reg,
                "rejection_reason": None,
            }
            trades_log.append(rec)
            filled_trades.append(rec)

        # 3. End-of-bar regime classification & mark-to-market equity
        latest_prices[sym] = bar.close
        reg_label, reg_inputs, reg_expl = classify_regime_at_bar(
            bars_for_sym[: idx + 1], config.regime_config
        )
        regimes_by_sym_ts[(sym, bar_close_utc)] = reg_label.value
        regime_obs.append(
            {
                "symbol": sym,
                "timestamp": bar_close_utc,
                "regime": reg_label.value,
                "config_version": config.regime_config.config_version,
                "inputs": reg_inputs,
                "explanation": reg_expl,
            }
        )

        mv = portfolio.market_value(latest_prices)
        eq = portfolio.equity(latest_prices)
        dd = portfolio.drawdown_pct(latest_prices)
        equity_curve.append(
            {
                "timestamp": bar_close_utc,
                "cash": portfolio.cash,
                "market_value": mv,
                "equity": eq,
                "drawdown_pct": dd,
                "regime": reg_label.value,
            }
        )

    perf = compute_performance_metrics(
        initial_capital=float(config.initial_capital),
        equity_curve=equity_curve,
        closed_trades=closed_trades,
        all_filled_trades=filled_trades,
        annualization_periods=config.annualization_periods,
        risk_free_rate=config.risk_free_rate,
    )
    regime_breakdown = compute_regime_grouped_performance(
        closed_trades=closed_trades,
        equity_curve=equity_curve,
    )
    sig_evals, sig_summary = evaluate_institutional_signals(
        signals_by_symbol=dataset.signals_by_symbol,
        candles_by_symbol=dataset.candles_by_symbol,
        regimes_by_symbol_ts=regimes_by_sym_ts,
        horizons=config.forward_horizons,
    )

    status = (
        BacktestRunStatus.COMPLETED_QUALIFIED
        if dataset.warnings
        else BacktestRunStatus.COMPLETED
    )
    return BacktestExecutionOutput(
        status=status,
        data_coverage_pct=dataset.data_coverage_pct,
        warnings=dataset.warnings,
        trades=trades_log,
        equity_curve=equity_curve,
        regime_observations=regime_obs,
        signal_evaluations=sig_evals,
        performance=perf,
        regime_breakdown=regime_breakdown,
        signal_summary=sig_summary,
    )
