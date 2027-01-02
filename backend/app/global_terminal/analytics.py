"""Formulas for the Global Terminal. Ported from Terminal Zero (MIT) and checked against its test values."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import math
import re
from typing import Any
from zoneinfo import ZoneInfo

Series = Sequence[tuple[float, float]]  # (seconds since 1970, value)
DAY = 86_400


def number(value: Any) -> float | None:
    """A finite number, or None."""
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def pct(last: float | None, before: float | None) -> float | None:
    return (last / before - 1) * 100 if last and before and last > 0 and before > 0 else None


# --- Statistics ---


def returns(series: Series) -> list[float]:
    return [b[1] / a[1] - 1 for a, b in zip(series, series[1:]) if a[1] > 0 and b[1] > 0]


def _quantile(ordered: list[float], q: float) -> float:
    pos = q * (len(ordered) - 1)
    low = math.floor(pos)
    return ordered[low] + (ordered[low + 1] - ordered[low]) * (pos - low) if low + 1 < len(ordered) else ordered[low]


def stats(series: Series, periods_per_year: float) -> dict[str, float | None]:
    r = returns(series)
    if len(r) < 2:
        return dict.fromkeys(("total_return", "volatility", "sharpe", "max_drawdown", "var95"))
    mean = sum(r) / len(r)
    sd = math.sqrt(sum((x - mean) ** 2 for x in r) / (len(r) - 1))
    peak, worst = series[0][1], 0.0
    for _, price in series:
        peak = max(peak, price)
        worst = min(worst, price / peak - 1 if peak > 0 else 0.0)
    return {
        "total_return": series[-1][1] / series[0][1] - 1 if series[0][1] > 0 else None,
        "volatility": sd * math.sqrt(periods_per_year),
        "sharpe": mean / sd * math.sqrt(periods_per_year) if sd > 0 else None,
        "max_drawdown": worst,
        "var95": -_quantile(sorted(r), 0.05),
    }


def align(a: Series, b: Series) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Keep only the days that both series have."""
    other = {math.floor(t / DAY): v for t, v in b}
    days = [(math.floor(t / DAY), v) for t, v in a]
    return [(d * DAY, v) for d, v in days if d in other], [(d * DAY, other[d]) for d, _ in days if d in other]


def correlation(x: Sequence[float], y: Sequence[float]) -> float | None:
    n = min(len(x), len(y))
    if n < 3:
        return None
    mx, my = sum(x[:n]) / n, sum(y[:n]) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx, syy = sum((a - mx) ** 2 for a in x[:n]), sum((b - my) ** 2 for b in y[:n])
    return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else None


def beta(asset: Series, benchmark: Series) -> tuple[float | None, float | None]:
    """Beta and correlation of daily returns on shared days."""
    a, b = align(asset, benchmark)
    ra, rb = returns(a), returns(b)
    n = min(len(ra), len(rb))
    if n < 3:
        return None, None
    ma, mb = sum(ra) / n, sum(rb) / n
    variance = sum((y - mb) ** 2 for y in rb)
    return (sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / variance if variance > 0 else None), correlation(ra, rb)


# --- Chart indicators. Each list matches the closes, with None until there is enough data. ---


def sma(c: Sequence[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(c)
    total = sum(c[:n])
    for i in range(n - 1, len(c)):
        if i >= n:
            total += c[i] - c[i - n]
        out[i] = total / n
    return out


def ema(c: Sequence[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(c)
    if len(c) < n:
        return out
    value = sum(c[:n]) / n
    out[n - 1] = value
    for i in range(n, len(c)):
        value += (c[i] - value) * 2 / (n + 1)
        out[i] = value
    return out


def bollinger(c: Sequence[float], n: int = 20, k: float = 2.0) -> tuple[list[float | None], list[float | None]]:
    upper: list[float | None] = [None] * len(c)
    lower: list[float | None] = [None] * len(c)
    for i in range(n - 1, len(c)):
        window = c[i - n + 1 : i + 1]
        mean = sum(window) / n
        sd = math.sqrt(sum((x - mean) ** 2 for x in window) / n)
        upper[i], lower[i] = mean + k * sd, mean - k * sd
    return upper, lower


def rsi(c: Sequence[float], n: int = 14) -> list[float | None]:
    out: list[float | None] = [None] * len(c)
    if len(c) <= n:
        return out
    moves = [b - a for a, b in zip(c, c[1:])]
    gain = sum(max(m, 0) for m in moves[:n]) / n
    loss = sum(max(-m, 0) for m in moves[:n]) / n

    def value() -> float:
        if loss == 0:
            return 50.0 if gain == 0 else 100.0
        return 100 - 100 / (1 + gain / loss)

    out[n] = value()
    for i in range(n, len(moves)):
        gain = (gain * (n - 1) + max(moves[i], 0)) / n
        loss = (loss * (n - 1) + max(-moves[i], 0)) / n
        out[i + 1] = value()
    return out


def macd(c: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[list[float | None], list[float | None]]:
    line = [None if f is None or s is None else f - s for f, s in zip(ema(c, fast), ema(c, slow))]
    known = [x for x in line if x is not None]
    padding: list[float | None] = [None] * (len(line) - len(known))
    return line, padding + ema(known, signal)


# --- Options and curves ---


def _cdf(x: float) -> float:
    return 0.5 * math.erfc(-x / math.sqrt(2))


def black_scholes(s: float, k: float, t: float, r: float, v: float, call: bool) -> dict[str, float] | None:
    """Price, delta and gamma. `t` is in years; `r` and `v` are fractions."""
    if not (s > 0 and k > 0 and t > 0 and v > 0):
        return None
    root = math.sqrt(t)
    d1 = (math.log(s / k) + (r + v * v / 2) * t) / (v * root)
    d2, discount = d1 - v * root, math.exp(-r * t)
    price = s * _cdf(d1) - k * discount * _cdf(d2) if call else k * discount * _cdf(-d2) - s * _cdf(-d1)
    density = math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi)
    return {"price": price, "delta": _cdf(d1) if call else _cdf(d1) - 1, "gamma": density / (s * v * root)}


def curve_at(xs: Sequence[float], ys: Sequence[float], at: Sequence[float]) -> list[float]:
    """Smooth curve through the points that never overshoots them (Fritsch-Carlson)."""
    n = len(xs)
    if n < 2:
        return [ys[0]] * len(at) if n else []
    d = [(ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i]) for i in range(n - 1)]
    m = [d[0], *[0.0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2 for i in range(1, n - 1)], d[-1]]
    for i in range(n - 1):
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        h = a * a + b * b
        if h > 9:
            m[i], m[i + 1] = 3 / math.sqrt(h) * a * d[i], 3 / math.sqrt(h) * b * d[i]
    out = []
    for x in at:
        if x <= xs[0] or x >= xs[-1]:
            out.append(ys[0] if x <= xs[0] else ys[-1])
            continue
        i = next(j for j in range(n - 1) if x <= xs[j + 1])
        h = xs[i + 1] - xs[i]
        t = (x - xs[i]) / h
        t2, t3 = t * t, t * t * t
        out.append(
            (2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h * m[i]
            + (3 * t2 - 2 * t3) * ys[i + 1] + (t3 - t2) * h * m[i + 1]
        )
    return out


# --- Screener: "chg > 3% and (vol > 5e6 or oi > 1e6)" ---

_TOKEN = re.compile(
    r"\s*(?:(?P<num>-?\d+(?:\.\d+)?(?:e-?\d+)?)(?P<pct>%)?|(?P<op><=|>=|!=|==|<|>|=)|(?P<par>[()])|(?P<id>[a-z_][a-z0-9_]*))",
    re.IGNORECASE,
)
_COMPARE = {
    "<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
    "=": lambda a, b: a == b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
}


class FilterError(ValueError):
    """The filter text is not valid. The message is safe to show."""


def compile_filter(text: str, fields: set[str]) -> Any:
    """Turn a filter into a function. It is parsed, never run as code."""
    if len(text) > 500:
        raise FilterError("The filter is too long.")
    tokens: list[tuple[str, Any]] = []
    pos, text = 0, text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if m is None or m.end() == pos:
            raise FilterError(f'Unexpected "{text[pos:].strip()[:1]}" in the filter.')
        pos = m.end()
        if m["num"]:
            tokens.append(("num", float(m["num"]) / (100 if m["pct"] else 1)))
        elif m["op"]:
            tokens.append(("op", m["op"]))
        elif m["par"]:
            tokens.append((m["par"], None))
        else:
            word = m["id"].lower()
            tokens.append((word, None) if word in ("and", "or") else ("id", word))
    if not tokens:
        return lambda row: True
    at = 0

    def kind() -> str:
        return tokens[at][0] if at < len(tokens) else ""

    def take(wanted: str, label: str) -> Any:
        nonlocal at
        if kind() != wanted:
            raise FilterError(f"Expected {label} in the filter.")
        at += 1
        return tokens[at - 1][1]

    def either(depth: int) -> Any:
        nonlocal at
        parts = [both(depth)]
        while kind() == "or":
            at += 1
            parts.append(both(depth))
        return lambda row: any(p(row) for p in parts)

    def both(depth: int) -> Any:
        nonlocal at
        parts = [one(depth)]
        while kind() == "and":
            at += 1
            parts.append(one(depth))
        return lambda row: all(p(row) for p in parts)

    def one(depth: int) -> Any:
        nonlocal at
        if kind() == "(":
            if depth >= 20:
                raise FilterError("Too many brackets in the filter.")
            at += 1
            inner = either(depth + 1)
            take(")", "a closing bracket")
            return inner
        name = take("id", "a field name")
        if name not in fields:
            raise FilterError(f'"{name}" is not a field. Use {", ".join(sorted(fields))}.')
        compare = _COMPARE[take("op", "a comparison such as >")]
        limit = take("num", "a number")
        return lambda row: (v := number(row.get(name))) is not None and compare(v, limit)

    result = either(0)
    if at != len(tokens):
        raise FilterError("Unexpected text at the end of the filter.")
    return result


# --- Exchange hours ---


@dataclass(frozen=True)
class ExchangeHours:
    code: str
    name: str
    country: str
    zone: str
    opens: str
    closes: str
    lunch: tuple[str, str] | None = None
    weekend: tuple[int, ...] = (5, 6)  # Monday is 0


_H = ExchangeHours
EXCHANGES: tuple[ExchangeHours, ...] = (
    _H("NSE", "National Stock Exchange of India", "IN", "Asia/Kolkata", "09:15", "15:30"),
    _H("BSE", "BSE (Bombay)", "IN", "Asia/Kolkata", "09:15", "15:30"),
    _H("NYSE", "New York Stock Exchange", "US", "America/New_York", "09:30", "16:00"),
    _H("NASDAQ", "Nasdaq", "US", "America/New_York", "09:30", "16:00"),
    _H("TSX", "Toronto", "CA", "America/Toronto", "09:30", "16:00"),
    _H("BMV", "Mexico City", "MX", "America/Mexico_City", "08:30", "15:00"),
    _H("B3", "São Paulo", "BR", "America/Sao_Paulo", "10:00", "17:00"),
    _H("BYMA", "Buenos Aires", "AR", "America/Argentina/Buenos_Aires", "11:00", "17:00"),
    _H("LSE", "London", "GB", "Europe/London", "08:00", "16:30"),
    _H("EPA", "Paris", "FR", "Europe/Paris", "09:00", "17:30"),
    _H("AMS", "Amsterdam", "NL", "Europe/Amsterdam", "09:00", "17:30"),
    _H("XETRA", "Frankfurt (Xetra)", "DE", "Europe/Berlin", "09:00", "17:30"),
    _H("SIX", "Zurich", "CH", "Europe/Zurich", "09:00", "17:20"),
    _H("MIL", "Milan", "IT", "Europe/Rome", "09:00", "17:30"),
    _H("BME", "Madrid", "ES", "Europe/Madrid", "09:00", "17:30"),
    _H("STO", "Stockholm", "SE", "Europe/Stockholm", "09:00", "17:30"),
    _H("OSL", "Oslo", "NO", "Europe/Oslo", "09:00", "16:20"),
    _H("CPH", "Copenhagen", "DK", "Europe/Copenhagen", "09:00", "17:00"),
    _H("HEL", "Helsinki", "FI", "Europe/Helsinki", "10:00", "18:30"),
    _H("WSE", "Warsaw", "PL", "Europe/Warsaw", "09:00", "17:00"),
    _H("BIST", "Istanbul", "TR", "Europe/Istanbul", "10:00", "18:00"),
    _H("JSE", "Johannesburg", "ZA", "Africa/Johannesburg", "09:00", "17:00"),
    _H("TADAWUL", "Riyadh", "SA", "Asia/Riyadh", "10:00", "15:00", None, (4, 5)),
    _H("ADX", "Abu Dhabi", "AE", "Asia/Dubai", "10:00", "15:00"),
    _H("TSE", "Tokyo", "JP", "Asia/Tokyo", "09:00", "15:30", ("11:30", "12:30")),
    _H("KRX", "Seoul", "KR", "Asia/Seoul", "09:00", "15:30"),
    _H("SSE", "Shanghai", "CN", "Asia/Shanghai", "09:30", "15:00", ("11:30", "13:00")),
    _H("SZSE", "Shenzhen", "CN", "Asia/Shanghai", "09:30", "15:00", ("11:30", "13:00")),
    _H("HKEX", "Hong Kong", "HK", "Asia/Hong_Kong", "09:30", "16:00", ("12:00", "13:00")),
    _H("TWSE", "Taipei", "TW", "Asia/Taipei", "09:00", "13:30"),
    _H("SGX", "Singapore", "SG", "Asia/Singapore", "09:00", "17:00", ("12:00", "13:00")),
    _H("BURSA", "Kuala Lumpur", "MY", "Asia/Kuala_Lumpur", "09:00", "17:00", ("12:30", "14:30")),
    _H("SET", "Bangkok", "TH", "Asia/Bangkok", "10:00", "16:30", ("12:30", "14:30")),
    _H("IDX", "Jakarta", "ID", "Asia/Jakarta", "09:00", "15:50", ("12:00", "13:30")),
    _H("PSE", "Manila", "PH", "Asia/Manila", "09:30", "15:00", ("12:00", "13:00")),
    _H("HOSE", "Ho Chi Minh City", "VN", "Asia/Ho_Chi_Minh", "09:00", "15:00", ("11:30", "13:00")),
    _H("ASX", "Sydney", "AU", "Australia/Sydney", "10:00", "16:00"),
    _H("NZX", "Wellington", "NZ", "Pacific/Auckland", "10:00", "16:45"),
)


def session(ex: ExchangeHours, now: datetime, holidays: set[date]) -> dict[str, Any]:
    """Whether an exchange is open, and how many minutes until that changes."""
    local = now.astimezone(ZoneInfo(ex.zone))

    def at(day: date, clock: str) -> datetime:
        hour, minute = clock.split(":")
        return datetime(day.year, day.month, day.day, int(hour), int(minute), tzinfo=local.tzinfo)

    today = local.date()
    state, change = "closed", None
    if today.weekday() in ex.weekend:
        state = "weekend"
    elif today in holidays:
        state = "holiday"
    elif at(today, ex.opens) <= local < at(today, ex.closes):
        state, change = "open", at(today, ex.closes)
        if ex.lunch and local < at(today, ex.lunch[0]):
            change = at(today, ex.lunch[0])
        elif ex.lunch and local < at(today, ex.lunch[1]):
            state, change = "lunch", at(today, ex.lunch[1])
    if change is None:
        for ahead in range(20):
            day = today + timedelta(days=ahead)
            if day.weekday() not in ex.weekend and day not in holidays and at(day, ex.opens) > local:
                change = at(day, ex.opens)
                break
    minutes = None if change is None else int((change.timestamp() - local.timestamp()) // 60)
    return {"state": state, "local": local.strftime("%H:%M"), "minutes": minutes}


# --- SDMX, the format central banks use ---


def parse_sdmx(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """[{key: {DIM: code}, label: {DIM: name}, obs: [(period, value)]}]"""
    root = answer.get("data") or answer
    structure = root.get("structure") or (root.get("structures") or [None])[0]
    if not structure or not root.get("dataSets"):
        return []
    dims = structure["dimensions"]["series"]
    periods = structure["dimensions"]["observation"][0]["values"]
    out = []
    for key, series in (root["dataSets"][0].get("series") or {}).items():
        codes, names = {}, {}
        for dim, index in zip(dims, key.split(":")):
            value = dim["values"][int(index)]
            codes[dim["id"]], names[dim["id"]] = value["id"], value.get("name") or value["id"]
            if isinstance(names[dim["id"]], dict):
                names[dim["id"]] = names[dim["id"]].get("en") or value["id"]
        obs = [(periods[int(i)]["id"], number(v[0])) for i, v in (series.get("observations") or {}).items() if v]
        out.append({"key": codes, "label": names, "obs": sorted((p, v) for p, v in obs if v is not None)})
    return out
