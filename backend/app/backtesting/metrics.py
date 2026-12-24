"""Deterministic performance and risk-adjusted metrics for M3.7 Backtesting."""

import math
from typing import Any

from app.backtesting.schemas import BacktestPerformanceMetrics


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def _sample_std(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    var = sum((x - m) ** 2 for x in xs) / (len(xs) - 1)
    return math.sqrt(max(0.0, var))


def compute_performance_metrics(
    *,
    initial_capital: float,
    equity_curve: list[dict[str, Any]],
    closed_trades: list[dict[str, Any]],
    all_filled_trades: list[dict[str, Any]],
    annualization_periods: int = 252,
    risk_free_rate: float = 0.0,
) -> BacktestPerformanceMetrics:
    """Compute return, risk, trade, and risk-adjusted metrics with safe zero-denominator handling."""
    notes: list[str] = []
    if initial_capital <= 0 or not equity_curve:
        notes.append("Insufficient equity observations or non-positive initial capital.")
        return BacktestPerformanceMetrics(insufficient_observation_notes=notes)

    equities = [float(p["equity"]) for p in equity_curve]
    final_equity = equities[-1]
    abs_pnl = round(final_equity - initial_capital, 4)
    cum_ret = (final_equity - initial_capital) / initial_capital
    total_ret_pct = round(cum_ret * 100.0, 4)

    # Bar-to-bar returns
    bar_returns: list[float] = []
    for i in range(1, len(equities)):
        prev_eq = equities[i - 1]
        if prev_eq > 0:
            bar_returns.append((equities[i] - prev_eq) / prev_eq)

    # Max drawdown & duration
    peak = equities[0]
    max_dd = 0.0
    cur_dur = 0
    max_dur = 0
    for eq in equities:
        if eq >= peak:
            peak = eq
            cur_dur = 0
        else:
            cur_dur += 1
            max_dur = max(max_dur, cur_dur)
            if peak > 0:
                max_dd = max(max_dd, (peak - eq) / peak)
    max_dd_pct = round(max_dd * 100.0, 4)

    # Annualized return (only meaningful for >= 5 bars)
    ann_ret_pct: float | None = None
    if len(bar_returns) >= 5 and (1.0 + cum_ret) > 0:
        ann_ret = (1.0 + cum_ret) ** (annualization_periods / len(bar_returns)) - 1.0
        ann_ret_pct = round(ann_ret * 100.0, 4)
    else:
        notes.append("Annualized return unavailable: fewer than 5 return observations.")

    # Volatility & Sharpe
    vol: float | None = None
    sharpe: float | None = None
    if len(bar_returns) >= 2:
        std_r = _sample_std(bar_returns)
        vol = round(std_r * math.sqrt(annualization_periods), 6)
        rf_per_bar = risk_free_rate / annualization_periods
        excess_mean = _mean([r - rf_per_bar for r in bar_returns])
        if std_r > 0:
            sharpe = round((excess_mean / std_r) * math.sqrt(annualization_periods), 4)
        else:
            notes.append("Sharpe ratio unavailable: zero return volatility.")
    else:
        notes.append("Volatility and Sharpe unavailable: fewer than 2 return observations.")

    # Downside deviation & Sortino
    downside_dev: float | None = None
    sortino: float | None = None
    if len(bar_returns) >= 2:
        rf_per_bar = risk_free_rate / annualization_periods
        downside_sq = [min(0.0, r - rf_per_bar) ** 2 for r in bar_returns]
        dd_bar = math.sqrt(sum(downside_sq) / len(bar_returns))
        downside_dev = round(dd_bar * math.sqrt(annualization_periods), 6)
        excess_mean = _mean([r - rf_per_bar for r in bar_returns])
        if dd_bar > 0:
            sortino = round((excess_mean / dd_bar) * math.sqrt(annualization_periods), 4)
        else:
            notes.append("Sortino ratio unavailable: zero downside deviation.")

    # Historical VaR (95%) only when >= 20 return observations
    var_95: float | None = None
    if len(bar_returns) >= 20:
        sorted_rets = sorted(bar_returns)
        idx = max(0, int(math.floor(0.05 * len(sorted_rets))) - 1)
        var_95 = round(sorted_rets[idx], 6)
    else:
        notes.append("Historical VaR(95%) unavailable: requires >= 20 return observations.")

    calmar: float | None = None
    if ann_ret_pct is not None and max_dd_pct > 0:
        calmar = round(ann_ret_pct / max_dd_pct, 4)

    # Trade metrics
    total_trades = len(closed_trades)
    wins = [float(t["realized_pnl"]) for t in closed_trades if float(t["realized_pnl"]) > 0]
    losses = [float(t["realized_pnl"]) for t in closed_trades if float(t["realized_pnl"]) < 0]
    win_rate = round(len(wins) / total_trades, 4) if total_trades > 0 else None
    avg_profit = round(_mean(wins), 4) if wins else None
    avg_loss = round(_mean(losses), 4) if losses else None
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor = round(gross_profit / gross_loss, 4) if gross_loss > 0 else None
    avg_hold = (
        round(_mean([float(t.get("holding_bars", 0)) for t in closed_trades]), 2)
        if total_trades > 0
        else None
    )

    fees_list = [float(t.get("fees", 0.0)) for t in all_filled_trades]
    slip_list = [float(t.get("slippage", 0.0)) for t in all_filled_trades]
    avg_tx_cost = round(_mean(fees_list), 4) if fees_list else None
    total_slip = round(sum(slip_list), 4)

    return BacktestPerformanceMetrics(
        total_return_pct=total_ret_pct,
        absolute_pnl=abs_pnl,
        cumulative_return=round(cum_ret, 6),
        annualized_return_pct=ann_ret_pct,
        max_drawdown_pct=max_dd_pct,
        max_drawdown_duration_bars=max_dur,
        volatility=vol,
        downside_deviation=downside_dev,
        historical_var_95=var_95,
        sharpe_ratio=sharpe,
        sortino_ratio=sortino,
        calmar_ratio=calmar,
        total_trades=total_trades,
        winning_trades=len(wins),
        losing_trades=len(losses),
        win_rate=win_rate,
        avg_profit=avg_profit,
        avg_loss=avg_loss,
        profit_factor=profit_factor,
        avg_holding_bars=avg_hold,
        avg_transaction_cost=avg_tx_cost,
        total_slippage_impact=total_slip,
        insufficient_observation_notes=notes,
    )
