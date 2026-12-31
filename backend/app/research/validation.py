"""Tests strategies and IFI's detector on stored history, and explains why the weak ones fail."""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from math import sqrt
from typing import Any

import numpy as np

from app.backtesting.engine import BacktestExecutionOutput, run_deterministic_backtest
from app.backtesting.enums import PositionSizingMethod, SignalDirection
from app.backtesting.schemas import BacktestConfigRequest, HistoricalSignalInput
from app.backtesting.validation import ValidatedHistoricalDataset
from app.paper_trading.schemas import TransactionCostConfig
from app.research.data import ResearchData
from app.research.strategies import STRATEGIES

TEST_SHARE = 0.3  # The newest 30% of the history is kept apart as unseen data.
MIN_TRADES = 30
VOLUME_LIMIT = 0.05  # An order may take at most 5% of a bar's volume.
RANDOM_TRIALS = 500


def slice_data(d: ResearchData, start: int, end: int) -> ResearchData:
    last = d.candles[end - 1].close_time
    return ResearchData(
        **{
            **d.__dict__,
            "candles": d.candles[start:end],
            "taker_buy_share": d.taker_buy_share[start:end],
            "scores": [s for s in d.scores if d.candles[start].open_time <= s.window_end <= last],
        }
    )


def finds_future_data(d: ResearchData, positions: Callable[[ResearchData], np.ndarray], *, cuts: int = 12) -> bool:
    """True if a decision changes when later data is removed. Such a strategy looks into the future."""
    full = positions(d)
    for cut in np.linspace(60, len(d.candles) - 1, cuts, dtype=int):
        if not np.array_equal(positions(slice_data(d, 0, int(cut))), full[:cut]):
            return True
    return False


def run_positions(
    d: ResearchData, wanted: np.ndarray, *, fee_bps: float, slippage_bps: float
) -> BacktestExecutionOutput:
    """Trade a list of wanted positions with the existing backtest engine: next open, costs, limited volume."""
    signals = []
    for i in range(len(wanted) - 1):
        before = bool(wanted[i - 1]) if i else False
        if bool(wanted[i]) == before:
            continue
        bar = d.candles[i]
        signals.append(
            HistoricalSignalInput(
                symbol=d.symbol,
                signal_timestamp=bar.close_time,
                direction=SignalDirection.BULLISH if wanted[i] else SignalDirection.BEARISH,
                strength_score=100,
                available_fill_quantity=max(Decimal("0.00000001"), bar.volume * Decimal(str(VOLUME_LIMIT)))
                if wanted[i]
                else None,
                is_synthetic=d.is_synthetic,
            )
        )
    first, last = d.candles[0].open_time, d.candles[-1].close_time
    config = BacktestConfigRequest(
        name="research", market=d.market, symbols=[d.symbol], timeframe=d.timeframe, start_time=first,
        end_time=last + timedelta(seconds=1), initial_capital=Decimal("100000"),
        position_sizing_method=PositionSizingMethod.PCT_OF_EQUITY, position_size_pct=Decimal("0.95"),
        entry_strength_threshold=50, exit_after_bars=len(d.candles) + 1,
        cost_config=TransactionCostConfig(
            fee_bps=Decimal(str(fee_bps)), slippage_bps=Decimal(str(slippage_bps)), min_fee=Decimal("0")
        ),
        annualization_periods=d.bars_per_year,
    )
    return run_deterministic_backtest(
        config=config,
        dataset=ValidatedHistoricalDataset(
            candles_by_symbol={d.symbol: d.candles}, signals_by_symbol={d.symbol: signals}, data_coverage_pct=100.0,
            warnings=[], duplicate_candles_removed=0, duplicate_signals_removed=0, out_of_order_corrected=False,
        ),
    )


def _brief(out: BacktestExecutionOutput) -> dict[str, Any]:
    p = out.performance
    return {
        "return_pct": p.total_return_pct,
        "sharpe": p.sharpe_ratio,
        "max_drawdown_pct": p.max_drawdown_pct,
        "trades": p.total_trades,
        "win_rate": p.win_rate,
        "profit_factor": p.profit_factor,
        "costs": round(
            float(sum((t["fees"] + t["slippage"] for t in out.trades if t["fill_price"] is not None), Decimal("0"))), 2
        ),
    }


def beats_random(d: ResearchData, wanted: np.ndarray, *, cost: float, seed: int = 7) -> float | None:
    """Share of random entries that did worse: same number of trades, same holding times, other moments."""
    opens = np.array([float(b.open) for b in d.candles])
    spans, start = [], None
    for i, held in enumerate(wanted[:-1]):
        if held and start is None:
            start = i + 1
        elif not held and start is not None:
            spans.append((start, i + 1))
            start = None
    if start is not None and start < len(opens) - 1:
        spans.append((start, len(opens) - 1))
    if len(spans) < 5:
        return None
    lengths = np.array([b - a for a, b in spans])
    actual = np.mean([opens[b] / opens[a] - 1 - cost for a, b in spans])
    rng = np.random.default_rng(seed)
    worse = 0
    for _ in range(RANDOM_TRIALS):
        starts = np.array([rng.integers(0, len(opens) - n) for n in lengths])
        worse += np.mean(opens[starts + lengths] / opens[starts] - 1 - cost) < actual
    return round(worse / RANDOM_TRIALS, 3)


def compare_strategies(d: ResearchData, *, fee_bps: float = 10.0, slippage_bps: float = 5.0) -> dict[str, Any]:
    split = int(len(d.candles) * (1 - TEST_SHARE))
    cost = 2 * (fee_bps + slippage_bps) / 10_000
    results: list[dict[str, Any]] = []
    for s in STRATEGIES:
        row: dict[str, Any] = {"key": s.key, "name": s.name, "description": s.description}
        if s.needs == "scores" and not d.scores:
            results.append({**row, "status": "NOT_TESTED", "reasons": ["No IFI flow scores are stored for this history."]})
            continue
        if finds_future_data(d, s.positions):
            results.append({**row, "status": "REJECTED", "reasons": ["Its decisions used later data, so its results mean nothing."]})
            continue
        wanted = s.positions(d)
        full = run_positions(d, wanted, fee_bps=fee_bps, slippage_bps=slippage_bps)
        # Decisions come from the full history, so the averages at the split are already warmed up.
        known = run_positions(slice_data(d, 0, split), wanted[:split], fee_bps=fee_bps, slippage_bps=slippage_bps)
        unseen = run_positions(slice_data(d, split, len(d.candles)), wanted[split:], fee_bps=fee_bps, slippage_bps=slippage_bps)
        free = run_positions(d, wanted, fee_bps=0, slippage_bps=0)
        step = max(1, len(full.equity_curve) // 200)
        results.append(
            {
                **row,
                "status": "TESTED",
                "full": _brief(full),
                "known": _brief(known),
                "unseen": _brief(unseen),
                "return_without_costs_pct": free.performance.total_return_pct,
                "better_than_random": beats_random(d, wanted, cost=cost) if s.key != "buy_and_hold" else None,
                "regimes": [
                    {"regime": g.regime.value, "trades": g.trade_count, "pnl": g.total_pnl, "win_rate": g.win_rate}
                    for g in full.regime_breakdown
                    if g.trade_count
                ],
                "equity": [
                    {"t": p["timestamp"].isoformat(), "v": round(float(p["equity"]), 2)}
                    for p in [*full.equity_curve[::step], full.equity_curve[-1]]
                ],
            }
        )
    benchmark = results[0]
    for r in results[1:]:
        if r["status"] == "TESTED":
            r["verdict"], r["reasons"] = judge(r, benchmark)
    benchmark["verdict"], benchmark["reasons"] = "BENCHMARK", ["The other strategies are compared with this one."]
    return {
        "split_at": d.candles[split].open_time.isoformat(),
        "costs": {"fee_bps": fee_bps, "slippage_bps": slippage_bps, "volume_limit_pct": 100 * VOLUME_LIMIT},
        "strategies": results,
        "detector": validate_detector(d, cost=cost),
    }


def judge(r: dict[str, Any], benchmark: dict[str, Any]) -> tuple[str, list[str]]:
    """PASSED only if it survives costs, unseen data, the benchmark and a comparison with chance."""
    full, unseen, bench = r["full"], r["unseen"], benchmark["unseen"]
    if full["trades"] == 0 and not (full["return_pct"] or 0):
        return "NO_TRADES", ["Its conditions never occurred in this history."]
    fails: list[str] = []
    if full["return_pct"] <= 0:
        gross = r["return_without_costs_pct"]
        if gross > 0:
            fails.append(f"Costs used up the gain: {gross:+.1f}% before costs, {full['return_pct']:+.1f}% after.")
        else:
            fails.append(f"It lost money even without costs ({gross:+.1f}%).")
    if unseen["return_pct"] is not None and unseen["return_pct"] <= 0:
        fails.append(f"It lost {abs(unseen['return_pct']):.1f}% on the newest data, which it had not been compared on.")
    if (unseen["return_pct"] or 0) <= (bench["return_pct"] or 0):
        fails.append(f"Buy and hold did better on the newest data ({bench['return_pct']:+.1f}% against {unseen['return_pct']:+.1f}%).")
    chance = r["better_than_random"]
    if chance is not None and chance < 0.95:
        fails.append(f"Its timing beat {chance:.0%} of random entries. At least 95% is needed to rule out luck.")
    losing = [g for g in r["regimes"] if g["pnl"] < 0]
    if losing:
        worst = min(losing, key=lambda g: g["pnl"])
        fails_note = f"Its largest losses came in this market phase: {worst['regime'].replace('_', ' ').lower()}."
    else:
        fails_note = None
    if fails:
        return "FAILED", fails + ([fails_note] if fails_note else [])
    if full["trades"] < MIN_TRADES or chance is None:
        return "UNPROVEN", [f"It did well, but {full['trades']} trades are too few. At least {MIN_TRADES} are needed."]
    return "PASSED", [
        "It made money after costs, on unseen data, against buy and hold and against random entries.",
        "A pass on past data does not promise future profit.",
    ]


def wilson(hits: int, n: int) -> tuple[float, float]:
    """95% confidence interval of a rate."""
    if n == 0:
        return 0.0, 1.0
    z, p = 1.96, hits / n
    centre, spread = p + z * z / (2 * n), z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return round((centre - spread) / (1 + z * z / n), 4), round((centre + spread) / (1 + z * z / n), 4)


def validate_detector(d: ResearchData, *, cost: float, horizons: tuple[int, ...] = (1, 3, 6, 12)) -> dict[str, Any]:
    """Measure what happened after IFI's saved signals: direction, false positives, persistence and delay."""
    signals = [
        s for s in d.scores
        if max(s.buying_strength, s.selling_strength) >= 65 and abs(s.buying_strength - s.selling_strength) >= 5
    ]
    if not signals:
        return {
            "status": "NOT_TESTED",
            "reason": "No strong IFI flow signals are stored for this history. They need live individual trades.",
        }
    opens = [b.open_time for b in d.candles]
    price = np.array([float(b.open) for b in d.candles] + [float(d.candles[-1].close)])
    all_moves = {h: price[h:] / price[:-h] - 1 for h in horizons if h < len(price)}
    rows = []
    for h in all_moves:
        moves = []
        for s in signals:
            i = int(np.searchsorted(opens, s.window_end))  # The first bar that opens after the signal.
            if i + h < len(price) and i < len(opens):
                sign = 1 if s.buying_strength > s.selling_strength else -1
                moves.append(sign * (price[i + h] / price[i] - 1))
        n, hits = len(moves), sum(1 for m in moves if m > 0)
        if not n:
            continue
        low, high = wilson(hits, n)
        rows.append(
            {
                "bars_later": h, "signals": n, "correct_direction": round(hits / n, 4), "range_low": low, "range_high": high,
                "false_positive_rate": round(sum(1 for m in moves if m <= cost) / n, 4),
                "average_move_pct": round(100 * float(np.mean(moves)), 4),
                "usual_move_pct": round(100 * float(np.mean(np.abs(all_moves[h]))), 4),
                "proven": low > 0.5 and n >= MIN_TRADES,
            }
        )
    ordered = sorted(d.scores, key=lambda s: s.window_end)
    following = [
        (a.buying_strength > a.selling_strength) == (b.buying_strength > b.selling_strength)
        for a, b in zip(ordered, ordered[1:], strict=False)
        if max(a.buying_strength, a.selling_strength) >= 65
    ]
    delays = sorted((s.created_at - s.window_end).total_seconds() for s in signals if s.created_at >= s.window_end)
    proven = any(r["proven"] for r in rows)
    return {
        "status": "TESTED",
        "signals": len(signals),
        "horizons": rows,
        "persistence": round(sum(following) / len(following), 4) if following else None,
        "median_delay_seconds": round(delays[len(delays) // 2], 1) if delays else None,
        "conclusion": (
            "The signals pointed the right way more often than chance at one or more horizons. Several horizons were "
            "tested, so confirm this on new data."
            if proven
            else "There is no proof yet that the signals predict direction. Treat them as a description of activity only."
        ),
        "false_positive_meaning": "The price moved against the signal, or by less than the cost of a trade.",
    }
