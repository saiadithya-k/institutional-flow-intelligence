"""Simple strategies to compare. Each decides at a bar's close from that bar and earlier ones only.

`positions(...)` returns, for each bar, whether the strategy wants to hold the stock after that close.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from app.research.data import ResearchData


@dataclass(frozen=True)
class Strategy:
    key: str
    name: str
    description: str
    positions: Callable[[ResearchData], np.ndarray]
    needs: str = "candles"


def _arrays(d: ResearchData) -> tuple[np.ndarray, ...]:
    c = d.candles
    return tuple(np.array([float(getattr(b, k)) for b in c]) for k in ("open", "high", "low", "close", "volume"))


def rolling_mean(x: np.ndarray, n: int) -> np.ndarray:
    """Mean of the last n values up to and including each one; NaN until there are n."""
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        total = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1 :] = (total[n:] - total[:-n]) / n
    return out


def rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    for i in range(n - 1, len(x)):
        out[i] = x[i - n + 1 : i + 1].std()
    return out


def hold_until(enter: np.ndarray, leave: np.ndarray) -> np.ndarray:
    held, out = False, np.zeros(len(enter), dtype=bool)
    for i in range(len(enter)):
        held = bool(enter[i]) or (held and not leave[i])
        out[i] = held
    return out


def buy_and_hold(d: ResearchData) -> np.ndarray:
    return np.ones(len(d.candles), dtype=bool)


def trend(d: ResearchData) -> np.ndarray:
    close = _arrays(d)[3]
    fast, slow = rolling_mean(close, 10), rolling_mean(close, 40)
    return np.nan_to_num(fast) > np.nan_to_num(slow, nan=np.inf)


def breakout(d: ResearchData) -> np.ndarray:
    close = _arrays(d)[3]
    enter, leave = np.zeros(len(close), dtype=bool), np.zeros(len(close), dtype=bool)
    for i in range(20, len(close)):
        enter[i] = close[i] > close[i - 20 : i].max()
        leave[i] = close[i] < close[i - 10 : i].min()
    return hold_until(enter, leave)


def mean_reversion(d: ResearchData) -> np.ndarray:
    close = _arrays(d)[3]
    mean, std = rolling_mean(close, 20), rolling_std(close, 20)
    z = np.nan_to_num((close - mean) / np.where(std > 0, std, np.nan))
    return hold_until(z < -1.5, z > 0)


def buying_share(d: ResearchData) -> np.ndarray:
    """Share of the volume that was buying. Exchange-reported where available, otherwise estimated
    from where the price closed within the bar's range."""
    _, high, low, close, _ = _arrays(d)
    spread = high - low
    estimate = np.where(spread > 0, (close - low) / np.where(spread > 0, spread, 1), 0.5)
    return np.array([s if s is not None else e for s, e in zip(d.taker_buy_share, estimate, strict=True)])


def volume_accumulation(d: ResearchData) -> np.ndarray:
    volume = _arrays(d)[4]
    share = buying_share(d)
    usual = rolling_mean(np.insert(volume, 0, 0.0)[:-1], 20)  # The 20 bars before this one.
    signed = rolling_mean((2 * share - 1) * volume, 5)
    enter = np.nan_to_num(volume / usual) > 1.5
    enter &= share > 0.55
    leave = np.nan_to_num(signed) < 0
    return hold_until(enter, leave)


def flow_detector(d: ResearchData) -> np.ndarray:
    """Holds while IFI's own saved flow score says buying is strong. Uses a score only once its window closed."""
    by_end = {s.window_end: s for s in d.scores}
    enter, leave = np.zeros(len(d.candles), dtype=bool), np.zeros(len(d.candles), dtype=bool)
    ends = sorted(by_end)
    j = 0
    for i, bar in enumerate(d.candles):
        while j < len(ends) and ends[j] <= bar.close_time:
            s = by_end[ends[j]]
            enter[i] = s.buying_strength >= 65 and s.buying_strength >= s.selling_strength + 5
            leave[i] = s.selling_strength > s.buying_strength
            j += 1
    return hold_until(enter, leave)


STRATEGIES = (
    Strategy("buy_and_hold", "Buy and hold", "Buys once and keeps the position. The benchmark.", buy_and_hold),
    Strategy("trend", "Trend following", "Holds while the 10-bar average is above the 40-bar average.", trend),
    Strategy("breakout", "Breakout", "Buys a 20-bar high and sells at a 10-bar low.", breakout),
    Strategy("mean_reversion", "Mean reversion", "Buys far below the 20-bar average and sells at the average.", mean_reversion),
    Strategy(
        "volume_accumulation", "Volume accumulation (estimate)",
        "Buys when volume is 1.5 times normal and mostly buying. The buying share is an estimate for most sources.",
        volume_accumulation,
    ),
    Strategy("flow_detector", "IFI flow detector", "Holds while IFI's saved flow score shows strong buying.", flow_detector, "scores"),
)
