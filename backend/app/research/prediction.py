"""Experiments: predict direction with a small model, and learn a trading rule by trial and error.

Both are tested only on data that came after the data they learned from, and both must beat simple
alternatives. When they do not, the result says so and no forecast is given.
"""

from math import erf, sqrt
from typing import Any

import numpy as np

from app.research.data import ResearchData
from app.research.strategies import _arrays, buying_share, rolling_mean, rolling_std
from app.research.validation import run_positions, slice_data, wilson

FEATURES = (
    "Return of the last bar", "Return over 5 bars", "Return over 20 bars", "Distance from the 20-bar average",
    "Recent volatility", "Volume compared with normal", "Share of buying volume", "Buying share over 5 bars",
)
WARMUP = 40
FOLDS = 8


def build_features(d: ResearchData) -> np.ndarray:
    """One row per bar. Row i uses bar i and earlier bars only."""
    _, _, _, close, volume = _arrays(d)

    def change(n: int) -> np.ndarray:
        out = np.zeros(len(close))
        out[n:] = close[n:] / close[:-n] - 1
        return out

    one = change(1)
    share = buying_share(d)
    usual = rolling_mean(np.insert(volume, 0, 0.0)[:-1], 20)
    columns = (
        one, change(5), change(20), close / rolling_mean(close, 20) - 1, rolling_std(one, 20),
        np.log1p(np.nan_to_num(volume / np.where(usual > 0, usual, np.nan))), share, rolling_mean(share, 5),
    )
    return np.nan_to_num(np.column_stack(columns))


def fit_logistic(x: np.ndarray, y: np.ndarray, *, penalty: float = 5.0) -> np.ndarray:
    """Logistic regression with an intercept, by Newton's method. The penalty keeps weights small."""
    x = np.column_stack([np.ones(len(x)), x])
    ridge = penalty * np.eye(x.shape[1])
    ridge[0, 0] = 1e-6
    w = np.zeros(x.shape[1])
    for _ in range(25):
        p = 1 / (1 + np.exp(-np.clip(x @ w, -30, 30)))
        step = np.linalg.solve((x * (p * (1 - p))[:, None]).T @ x + ridge, x.T @ (y - p) - ridge @ w)
        w += step
        if np.abs(step).max() < 1e-8:
            break
    return w


def _apply(w: np.ndarray, x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(w[0] + x @ w[1:], -30, 30)))


def evaluate_prediction(d: ResearchData, *, horizon: int = 3, fee_bps: float = 10.0, slippage_bps: float = 5.0) -> dict[str, Any]:
    """Walk forward: learn from the past, predict the next block, move on. No block is ever seen before its test."""
    x = build_features(d)
    opens = _arrays(d)[0]
    n = len(opens)
    # Decided at the close of bar i, bought at the next open, judged `horizon` bars later.
    last = n - horizon - 1
    y = np.zeros(n)
    y[:last] = (opens[1 + horizon : n] > opens[1 : n - horizon])[:last]

    first_test = WARMUP + int((last - WARMUP) * 0.4)
    edges = np.linspace(first_test, last, FOLDS + 1, dtype=int)
    chance, base = np.full(n, np.nan), np.full(n, np.nan)
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        # Labels look ahead, so the last ones before the test block would leak its prices. Leave them out.
        train = slice(WARMUP, a - horizon)
        mean, std = x[train].mean(axis=0), x[train].std(axis=0)
        std[std == 0] = 1
        w = fit_logistic((x[train] - mean) / std, y[train])
        chance[a:b] = _apply(w, (x[a:b] - mean) / std)
        base[a:b] = y[train].mean()

    tested = ~np.isnan(chance)
    p, actual, usual = chance[tested], y[tested], base[tested]
    count = len(p)
    hits = int(((p > 0.5) == (actual > 0.5)).sum())
    simple_hits = int(((usual > 0.5) == (actual > 0.5)).sum())
    # Neighbouring labels overlap, so only every `horizon`-th one counts as independent evidence.
    independent = max(1, count // horizon)
    low, high = wilson(round(hits / count * independent), independent)
    brier, simple_brier = float(np.mean((p - actual) ** 2)), float(np.mean((usual - actual) ** 2))
    skill = 1 - brier / simple_brier if simple_brier else 0.0

    wanted = np.nan_to_num(chance) > 0.53
    start = int(edges[0])
    unseen = slice_data(d, start, n)
    traded = run_positions(unseen, wanted[start:], fee_bps=fee_bps, slippage_bps=slippage_bps).performance
    held = run_positions(unseen, np.ones(n - start, dtype=bool), fee_bps=fee_bps, slippage_bps=slippage_bps).performance

    simple = max(simple_hits / count, 0.5)
    reasons = []
    if low <= simple:
        reasons.append(
            f"It was right {hits / count:.1%} of the time. The likely range starts at {low:.1%}, not above the "
            f"{simple:.1%} of always guessing the more common direction."
        )
    if skill <= 0:
        reasons.append("Its probabilities were no better than the long-run average.")
    if (traded.total_return_pct or 0) <= 0:
        reasons.append(f"Trading on it returned {traded.total_return_pct:+.1f}% after costs.")
    useful = not reasons

    forecast = None
    if useful:
        train = slice(WARMUP, last)
        mean, std = x[train].mean(axis=0), x[train].std(axis=0)
        std[std == 0] = 1
        w = fit_logistic((x[train] - mean) / std, y[train])
        forecast = {
            "chance_of_rise": round(float(_apply(w, ((x[-1] - mean) / std)[None, :])[0]), 3),
            "after_bars": horizon,
            "from": d.candles[-1].close_time.isoformat(),
        }
    bins = []
    for lo in (0.0, 0.4, 0.45, 0.5, 0.55, 0.6):
        hi = {0.0: 0.4, 0.6: 1.01}.get(lo, lo + 0.05)
        inside = (p >= lo) & (p < hi)
        if inside.sum() >= 10:
            bins.append({"predicted": round(float(p[inside].mean()), 3), "happened": round(float(actual[inside].mean()), 3), "count": int(inside.sum())})
    return {
        "experimental": True,
        "horizon_bars": horizon,
        "tested_predictions": count,
        "accuracy": round(hits / count, 4),
        "accuracy_low": low,
        "accuracy_high": high,
        "simple_accuracy": round(simple_hits / count, 4),
        "skill": round(skill, 4),
        "trading_return_pct": traded.total_return_pct,
        "buy_and_hold_return_pct": held.total_return_pct,
        "calibration": bins,
        "useful": useful,
        "verdict": "Better than simple guessing on past data. Still experimental." if useful else "No useful prediction was found.",
        "reasons": reasons or ["It beat simple guessing on accuracy, probability and return after costs."],
        "forecast": forecast,
        "features": list(FEATURES),
        "method": f"Logistic regression, {FOLDS} walk-forward blocks, a gap of {horizon} bars before each test block.",
    }


def _states(d: ResearchData) -> np.ndarray:
    """Describe each bar by trend, last move, volatility and buying: 3 x 3 x 2 x 2 = 36 market states."""
    close = _arrays(d)[3]
    ret = np.zeros(len(close))
    ret[1:] = close[1:] / close[:-1] - 1
    vol = np.nan_to_num(rolling_std(ret, 20))
    gap = np.nan_to_num(close / rolling_mean(close, 20) - 1)
    safe = np.where(vol > 0, vol, 1)
    trend_state = np.digitize(gap / safe, [-1, 1])
    move_state = np.digitize(ret / safe, [-0.5, 0.5])
    usual = np.nan_to_num(rolling_mean(vol, 40), nan=np.inf)
    share = np.nan_to_num(rolling_mean(buying_share(d), 5), nan=0.5)
    return trend_state * 12 + move_state * 4 + (vol > usual) * 2 + (share > 0.5)


def evaluate_learning_agent(
    d: ResearchData, *, fee_bps: float = 10.0, slippage_bps: float = 5.0, runs: int = 11, passes: int = 60
) -> dict[str, Any]:
    """Q-learning on the older 60% of the history, then a test on the rest with learning switched off.

    It is trained several times from different random starts, because one lucky run proves nothing.
    """
    states, opens = _states(d), _arrays(d)[0]
    cost = (fee_bps + slippage_bps) / 10_000
    split = int(len(opens) * 0.6)
    # Decided at the close of bar i: the reward is the move from the next open to the one after it.
    reward = np.zeros(len(opens))
    reward[:-2] = opens[2:] / opens[1:-1] - 1
    unseen = slice_data(d, split, len(opens))
    held = run_positions(unseen, np.ones(len(opens) - split, dtype=bool), fee_bps=fee_bps, slippage_bps=slippage_bps).performance
    results = []
    for seed in range(runs):
        rng = np.random.default_rng(seed)
        q = np.zeros((36, 2, 2))  # market state, holding now, hold next
        for n_pass in range(passes):
            explore, rate, holding = 0.5 * (1 - n_pass / passes) + 0.02, 0.05, 0
            dice, coins = rng.random(split), rng.integers(0, 2, split)
            for i in range(WARMUP, split - 3):
                s = states[i]
                a = int(coins[i]) if dice[i] < explore else int(q[s, holding, 1] > q[s, holding, 0])
                gain = a * reward[i] - cost * (a != holding)
                q[s, holding, a] += rate * (gain + 0.9 * q[states[i + 1], a].max() - q[s, holding, a])
                holding = a
        wanted, holding = np.zeros(len(opens), dtype=bool), 0
        for i in range(split, len(opens)):
            holding = int(q[states[i], holding, 1] > q[states[i], holding, 0])
            wanted[i] = holding
        out = run_positions(unseen, wanted[split:], fee_bps=fee_bps, slippage_bps=slippage_bps).performance
        results.append((out.total_return_pct or 0.0, out.max_drawdown_pct, out.total_trades))
    returns = sorted(r[0] for r in results)
    middle, bench = returns[len(returns) // 2], held.total_return_pct or 0.0
    better = sum(1 for r in returns if r > max(0.0, bench))
    # The chance that a fair coin gives at least this many winning runs.
    luck = 1 - 0.5 * (1 + erf((better - 0.5 - runs / 2) / sqrt(runs / 2)))
    reasons = []
    if middle <= 0:
        reasons.append(f"Its middle result was {middle:+.1f}% on unseen data, after costs.")
    if middle <= bench:
        reasons.append(f"Buy and hold returned {bench:+.1f}% over the same time.")
    if luck > 0.05:
        reasons.append(f"Only {better} of {runs} training runs beat both cash and buy and hold.")
    return {
        "experimental": True,
        "training_runs": runs,
        "unseen_bars": len(opens) - split,
        "middle_return_pct": middle,
        "worst_return_pct": returns[0],
        "best_return_pct": returns[-1],
        "buy_and_hold_return_pct": bench,
        "runs_that_beat_both": better,
        "average_trades": round(float(np.mean([r[2] for r in results])), 1),
        "worst_drawdown_pct": max(r[1] for r in results),
        "useful": not reasons,
        "verdict": "The learned rule held up on unseen data. Still experimental." if not reasons else "The learned rule did not hold up on unseen data.",
        "reasons": reasons or ["Most training runs beat cash and buy and hold on unseen data, after costs."],
        "method": "Tabular Q-learning with 36 market states. It can hold the stock or stay in cash.",
    }
