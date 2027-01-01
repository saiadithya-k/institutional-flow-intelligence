"""Research formulas on daily closing prices. Standard textbook methods, written for this project."""

import math
from typing import Any

import numpy as np

from app.global_terminal.analytics import black_scholes

Array = np.ndarray
DAY = 86_400


def per_year(times: Array) -> int:
    """A market closed at weekends has about 252 days a year, one that never closes has 365."""
    span = (times[-1] - times[0]) / DAY
    return 365 if span > 0 and (len(times) - 1) / span > 0.9 else 252


def changes(close: Array) -> Array:
    return close[1:] / close[:-1] - 1


def tearsheet(times: Array, close: Array) -> dict[str, float | None]:
    r, year = changes(close), per_year(times)
    days = (times[-1] - times[0]) / DAY
    growth = close / close[0]
    fall = growth / np.maximum.accumulate(growth) - 1
    below, longest = 0, 0
    for value in fall:
        below = below + 1 if value < 0 else 0
        longest = max(longest, below)
    sd, down = float(r.std(ddof=1)), float(np.sqrt(np.mean(np.minimum(r, 0) ** 2)))
    yearly = float(growth[-1] ** (365 / days) - 1) if days >= 180 else None
    cut = float(np.quantile(r, 0.05))
    spread = float(r.std())
    return {
        "total": float(growth[-1] - 1), "yearly": yearly, "volatility": sd * math.sqrt(year),
        "sharpe": float(r.mean()) / sd * math.sqrt(year) if sd > 0 else None,
        "sortino": float(r.mean()) / down * math.sqrt(year) if down > 0 else None,
        "calmar": yearly / -float(fall.min()) if yearly is not None and fall.min() < 0 else None,
        "worst_fall": float(fall.min()), "longest_below": longest, "var95": -cut, "cvar95": -float(r[r <= cut].mean()),
        "best": float(r.max()), "worst": float(r.min()), "up_days": float((r > 0).mean()),
        "skew": float(np.mean((r - r.mean()) ** 3)) / spread**3 if spread > 0 else None,
    }


def falls(close: Array) -> Array:
    return close / np.maximum.accumulate(close) - 1


def rolling(r: Array, n: int, f: Any) -> Array:
    return np.array([f(slice(i - n + 1, i + 1)) for i in range(n - 1, len(r))])


def group_effect(r: Array, groups: Array) -> dict[int, dict[str, float]]:
    """Average change of each group, and how far it is from the others in standard errors."""
    out = {}
    for g in sorted(set(groups.tolist())):
        mine, rest = r[groups == g], r[groups != g]
        if len(mine) < 2 or len(rest) < 2:
            continue
        error = math.sqrt(mine.var(ddof=1) / len(mine) + rest.var(ddof=1) / len(rest))
        out[g] = {"mean": float(mine.mean()), "up": float((mine > 0).mean()), "count": len(mine), "t": float(mine.mean() - rest.mean()) / error if error > 0 else 0.0}
    return out


def unit_root(y: Array) -> tuple[float, float | None]:
    """Dickey-Fuller test with one lag: its statistic, and the days to close half of a gap."""
    dy = np.diff(y)
    x = np.column_stack([np.ones(len(dy) - 1), y[1:-1], dy[:-1]])
    target = dy[1:]
    if len(target) < 20 or np.linalg.matrix_rank(x) < 3:
        return 0.0, None
    b, *_ = np.linalg.lstsq(x, target, rcond=None)
    left = target - x @ b
    error = math.sqrt(float(left @ left) / (len(target) - 3) * np.linalg.inv(x.T @ x)[1, 1])
    half = -math.log(2) / math.log(1 + b[1]) if -1 < b[1] < 0 else None
    return float(b[1] / error) if error > 0 else 0.0, half


def autocorrelation(x: Array, lags: int = 10) -> list[float]:
    z = x - x.mean()
    total = float(z @ z)
    return [float(z[k:] @ z[:-k]) / total if total > 0 else 0.0 for k in range(1, lags + 1)]


def variance_ratio(close: Array, n: int = 10) -> tuple[float, float]:
    """Above 1: moves tend to continue. Below 1: moves tend to reverse. The second number is the z-score."""
    r = np.diff(np.log(close))
    m, mu = len(r), float(r.mean())
    one = float(((r - mu) ** 2).sum()) / (m - 1)
    long = np.log(close)[n:] - np.log(close)[:-n]
    wide = float(((long - n * mu) ** 2).sum()) / (n * (m - n + 1) * (1 - n / m))
    ratio = wide / one if one > 0 else 1.0
    # Lo and MacKinlay's form, which stays valid when the size of moves changes over time.
    sq = (r - mu) ** 2
    spread = sum((2 * (n - k) / n) ** 2 * float(sq[k:] @ sq[:-k]) / float(sq.sum()) ** 2 for k in range(1, n))
    return ratio, (ratio - 1) / math.sqrt(spread) if spread > 0 else 0.0


# --- Portfolio ---


def covariance(r: Array) -> Array:
    """Sample covariance moved 20% toward no correlation, because short histories exaggerate links."""
    c = np.cov(r, rowvar=False)
    return 0.8 * c + 0.2 * np.diag(np.diag(c))


def risk_parity(c: Array) -> Array:
    """Weights that give every holding the same share of the risk."""
    w, n = 1 / np.sqrt(np.diag(c)), len(c)
    for _ in range(2000):
        old = w.copy()
        for i in range(n):  # Solved one holding at a time, which keeps every weight above zero.
            others = float(c[i] @ w) - c[i, i] * w[i]
            w[i] = (-others + math.sqrt(others**2 + 4 * c[i, i] / n)) / (2 * c[i, i])
        if np.abs(w - old).max() < 1e-12 * np.abs(w).max():
            break
    return w / w.sum()


def _simplex(v: Array) -> Array:
    u = np.sort(v)[::-1]
    total = np.cumsum(u) - 1
    k = np.nonzero(u - total / np.arange(1, len(v) + 1) > 0)[0][-1]
    return np.maximum(v - total[k] / (k + 1), 0)


def smallest_risk(c: Array) -> Array:
    """Weights with the lowest volatility, without borrowing or short selling."""
    w = np.full(len(c), 1 / len(c))
    step = 1 / float(np.linalg.eigvalsh(c)[-1])
    for _ in range(5000):
        new = _simplex(w - step * (c @ w))
        if np.abs(new - w).max() < 1e-10:
            break
        w = new
    return w


def risk_shares(w: Array, c: Array) -> Array:
    part = w * (c @ w)
    return part / part.sum()


def worst_window(r: Array, n: int) -> tuple[float, int]:
    """The worst change over n days in a row, and where it ended."""
    path = np.concatenate([[1.0], np.cumprod(1 + r)])
    moves = path[n:] / path[:-n] - 1
    return float(moves.min()), int(moves.argmin()) + n


# --- Ranking ---


def _ranks(x: Array) -> Array:
    _, place, count = np.unique(x, return_inverse=True, return_counts=True)
    return (np.cumsum(count) - (count - 1) / 2)[place]


def rank_correlation(a: Array, b: Array) -> float | None:
    x, y = _ranks(a), _ranks(b)
    return float(np.corrcoef(x, y)[0, 1]) if x.std() > 0 and y.std() > 0 else None


def factor_scores(prices: Array) -> dict[str, Array]:
    """Scores for the last day of a table of prices (days by stocks). Uses only those prices."""
    r = prices[1:] / prices[:-1] - 1
    raw = {
        "momentum": prices[-22] / prices[-127] - 1,  # Six months, without the newest month.
        "reversal": -(prices[-1] / prices[-22] - 1),
        "calm": -r[-63:].std(axis=0),
        "trend": prices[-1] / prices[-100:].mean(axis=0) - 1,
    }
    return {k: (v - v.mean()) / v.std() if v.std() > 0 else np.zeros_like(v) for k, v in raw.items()}


NEEDED_DAYS = 127


def total_score(scores: dict[str, Array]) -> Array:
    return sum(scores.values()) / len(scores)  # type: ignore[no-any-return]


def score_record(prices: Array, step: int = 21) -> list[float]:
    """Did a better score come before a better next month? One rank correlation for each month."""
    out = []
    for end in range(len(prices) - step, NEEDED_DAYS - 1, -step):
        link = rank_correlation(total_score(factor_scores(prices[:end])), prices[end - 1 + step] / prices[end - 1] - 1)
        if link is not None:
            out.append(link)
    return out[::-1]


# --- Event study ---


def event_paths(stock: Array, market: Array, days: list[int], before: int = 5, after: int = 10) -> Array:
    """Change beyond the market, added up from `before` days ahead of each event day."""
    out = []
    for d in days:
        known = slice(max(0, d - before - 120), d - before)
        if d - before < 60 or d + after >= len(stock):
            continue
        x, y = market[known], stock[known]
        slope = float(np.cov(x, y)[0, 1] / x.var(ddof=1)) if x.var() > 0 else 0.0
        base = float(y.mean() - slope * x.mean())
        window = slice(d - before, d + after + 1)
        out.append(np.cumsum(stock[window] - base - slope * market[window]))
    return np.array(out)


# --- Options and position size ---

# Each leg: +1 bought or -1 sold, call/put/share, and how many steps its strike is from the price.
OPTION_PLANS: dict[str, tuple[str, list[tuple[int, str, float]]]] = {
    "call": ("Buy a call", [(1, "call", 0)]),
    "put": ("Buy a put", [(1, "put", 0)]),
    "bull": ("Bull call spread", [(1, "call", 0), (-1, "call", 1)]),
    "bear": ("Bear put spread", [(1, "put", 0), (-1, "put", -1)]),
    "straddle": ("Buy a straddle", [(1, "call", 0), (1, "put", 0)]),
    "strangle": ("Buy a strangle", [(1, "call", 1), (1, "put", -1)]),
    "condor": ("Iron condor", [(-1, "call", 1), (1, "call", 2), (-1, "put", -1), (1, "put", -2)]),
    "covered": ("Covered call", [(1, "share", 0), (-1, "call", 1)]),
    "protect": ("Protective put", [(1, "share", 0), (1, "put", -1)]),
}


def option_plan(plan: str, price: float, volatility: float, years: float, rate: float, step: float) -> dict[str, Any]:
    """Cost, profit at the end for each price, and the chance of a profit under the same model."""
    legs = []
    for side, kind, away in OPTION_PLANS[plan][1]:
        strike = price * (1 + away * step)
        value = price if kind == "share" else black_scholes(price, strike, years, rate, volatility, kind == "call")["price"]  # type: ignore[index]
        legs.append({"side": side, "kind": kind, "strike": None if kind == "share" else strike, "premium": value})
    cost = sum(x["side"] * x["premium"] for x in legs)

    def at_end(s: Array) -> Array:
        worth = np.zeros_like(s)
        for x in legs:
            worth += x["side"] * (s if x["kind"] == "share" else np.maximum(s - x["strike"], 0) if x["kind"] == "call" else np.maximum(x["strike"] - s, 0))
        return worth - cost

    strikes = sorted({x["strike"] for x in legs if x["strike"]})
    corners = np.array([0.0, *strikes, strikes[-1] * 100])
    ends = at_end(corners)
    rising = float(at_end(np.array([corners[-1] * 2]))[0] - ends[-1]) / corners[-1]
    grid = np.linspace(price * max(0.0, 1 - 4 * step), price * (1 + 4 * step), 161)
    grid = np.unique(np.concatenate([grid, strikes]))
    fine = np.linspace(0, price * 4, 40_001)
    gain = at_end(fine)
    turns = np.nonzero(np.sign(gain[1:]) * np.sign(gain[:-1]) < 0)[0]
    even = [float(fine[i] - gain[i] * (fine[i + 1] - fine[i]) / (gain[i + 1] - gain[i])) for i in turns]
    spread = volatility * math.sqrt(years)
    z = (np.log(np.maximum(fine, 1e-12) / price) - (rate - volatility**2 / 2) * years) / spread
    below = 0.5 * np.vectorize(math.erfc)(-z / math.sqrt(2))
    chance = float(np.diff(below) @ (gain[1:] + gain[:-1] > 0)) + (1 - float(below[-1])) * float(gain[-1] > 0)
    return {
        "legs": legs, "cost": cost, "best": None if rising > 1e-9 else float(ends.max()), "worst": None if rising < -1e-9 else float(ends.min()),
        "even": even, "chance": chance, "points": [[float(s), float(v)] for s, v in zip(grid, at_end(grid))],
    }


def position_size(account: float, risk_percent: float, entry: float, stop: float) -> dict[str, float]:
    each = abs(entry - stop)
    by_risk = math.floor(account * risk_percent / 100 / each) if each > 0 else 0
    by_cash = math.floor(account / entry)
    units = min(by_risk, by_cash)
    return {"units": units, "value": units * entry, "loss": units * each, "limited_by_cash": float(by_cash < by_risk)}


def kelly(win_rate: float, payoff: float) -> float:
    """The share of money that grows fastest in theory, when the win rate and payoff are truly known."""
    return win_rate - (1 - win_rate) / payoff
