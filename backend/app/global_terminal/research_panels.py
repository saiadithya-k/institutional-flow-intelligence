"""India events and research commands.

The ideas come from the public QuantSkills catalogue (https://github.com/quantskills/quantskills).
Its projects use the GPL licence, so none of their code or text is used here.
"""

from collections.abc import Awaitable
from datetime import datetime, timezone
import math
import re
from typing import TYPE_CHECKING, Any

import numpy as np

from app.global_terminal import india
from app.global_terminal import public_data as read
from app.global_terminal import research_math as rm
from app.global_terminal.analytics import number
from app.global_terminal.build import Ask, Row, cards, col, lines, table
from app.global_terminal.markets import clean_symbol
from app.global_terminal.sources import SourceError

if TYPE_CHECKING:
    from app.global_terminal.company import Companies
    from app.global_terminal.markets import Markets

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
PAST = "This describes past prices. It is not a forecast or financial advice."


class ResearchPanels:
    """Mixed into Panels, which has `get`, `each` and `find`."""

    markets: "Markets"
    companies: "Companies"

    async def get(self, ask: Ask, code: str, url: str, *, ttl: float, **options: Any) -> Any:
        raise NotImplementedError

    async def each(self, ask: Ask, *parts: Awaitable[Any]) -> list[Any]:
        raise NotImplementedError

    async def find(self, ask: Ask) -> Row:
        raise NotImplementedError

    # --- India ---

    async def _nse(self, ask: Ask, feed: str) -> list[Row]:
        return india.read_events(await self.get(ask, "NSE", f"{india.FEEDS}{feed}.xml", ttl=300, text=True))

    async def _listed(self, ask: Ask) -> dict[str, str]:
        """Symbol and name of every company on the NSE. Needs no Upstox."""
        try:
            return india.read_listed(await self.get(ask, "NSE", india.LISTED, ttl=86400, text=True))
        except SourceError:
            return {}

    async def _google_news(self, ask: Ask, query: str, indian: bool) -> list[Row]:
        place = {"hl": "en-IN", "gl": "IN", "ceid": "IN:en"} if indian else {"hl": "en-US", "gl": "US", "ceid": "US:en"}
        text = await self.get(ask, "GOOGLENEWS", "https://news.google.com/rss/search", ttl=900, text=True, params={"q": query, **place})
        rows = read.read_feed(text, "Google News", 50)
        for r in rows:  # Google writes "Headline - Publisher".
            title, _, publisher = r["title"].rpartition(" - ")
            if title:
                r["title"], r["src"] = title, f"{publisher} (Google News)"
        return rows

    async def _indian_events(self, ask: Ask, symbol: str) -> Any:
        name = (await self._listed(ask)).get(symbol, "")
        parts = await self.each(ask, *(self._nse(ask, f) for f in ("Online_announcements", "Board_Meetings", "Corporate_action", "Financial_Results")))
        rows = [e for p in parts for e in p or [] if india.same_company(e, symbol, name)]
        return [table([col("at", "When", "ago"), col("tag", "Kind"), col("title", "Announcement", "link")], rows, title=name or symbol, sort="-at", empty="The NSE feeds have nothing from this company now.")], [
            "The NSE feeds hold only the newest announcements, about one day."]

    async def show_radar(self, ask: Ask) -> Any:
        level = ask.choose("tab", {"all": "All", **{k: v for k, v in india.LEVELS.items() if k != "other"}})
        wanted = ask.type_in("find", "Company or symbol (leave empty for all)", "", 60).strip().upper()
        events = await self._nse(ask, "Online_announcements")
        count = {k: sum(e["level"] == k for e in events) for k in india.LEVELS}
        rows = [{**e, "kind": e["tag"], "state": e["level"], "go": f"{e['sym']} CN", "sym": e["sym"] or "–"} for e in events
                if level in ("all", e["level"]) and (not wanted or wanted in e["company"].upper() or wanted == e["sym"])]
        return [
            cards([(india.LEVELS[k], n, "count", "") for k, n in count.items()], title="Announcements in the feed now"),
            table([col("at", "When", "ago"), col("sym", "Symbol", "go"), col("company", "Company"), col("state", "Type", "state"), col("kind", "Kind"), col("title", "Announcement", "link")], rows, limit=300, empty="Nothing matches."),
        ], ["From the public NSE announcements feed. The type comes from simple word rules and can be wrong, so read the document before you act on it."]

    async def show_cact(self, ask: Ask) -> Any:
        boards, actions = await self.each(ask, self._nse(ask, "Board_Meetings"), self._nse(ask, "Corporate_action"))

        def dated(rows: list[Row] | None) -> list[Row]:
            return [{**r, "day": india.meeting_day(r["title"]), "go": f"{r['sym']} CN"} for r in rows or []]

        columns = [col("day", "Date"), col("company", "Company"), col("title", "What", "link"), col("at", "Announced", "ago")]
        return [table(columns, dated(boards), title="Board meetings and results dates", sort="day"), table(columns, dated(actions), title="Dividends, bonus shares and splits", sort="day")], [
            "From the public NSE feeds. They hold only the newest items and are often empty at night and on holidays."]

    # --- Prices for research ---

    async def _closes(self, ask: Ask, symbol: str) -> tuple[Row, np.ndarray, np.ndarray]:
        row = await self.markets.resolve(symbol, is_owner=ask.is_owner, user_id=ask.user_id)
        bars = await self.markets.candles(row, "1d", is_owner=ask.is_owner)
        # Today's bar is not finished, so it does not count yet.
        start = ask.now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        bars = [b for b in bars if b[0] < start]
        return row, np.array([b[0] for b in bars]), np.array([b[4] for b in bars], dtype=float)

    async def _own(self, ask: Ask, least: int) -> tuple[Row, np.ndarray, np.ndarray]:
        row, times, close = await self._closes(ask, ask.symbol or "NIFTY")
        ask.symbol = row["sym"]
        if len(close) < least:
            raise SourceError(f"{row['sym']} has {len(close)} finished days of prices here. This needs at least {least}.")
        return row, times, close

    async def _together(self, ask: Ask, symbols: list[str], least: int) -> tuple[list[str], np.ndarray, np.ndarray]:
        """Closing prices on the days that every market has."""
        found = [f for f in await self.each(ask, *(self._closes(ask, s) for s in symbols)) if f is not None]
        kept = [f for f in found if len(f[2]) >= least]
        for row, _, close in (f for f in found if len(f[2]) < least):
            ask.problems.append(f"{row['sym']} is left out: it has only {len(close)} days of prices.")
        by_day = [{int(t // rm.DAY): c for t, c in zip(times, close)} for _, times, close in kept]
        days = sorted(set.intersection(*(set(d) for d in by_day))) if by_day else []
        if len(kept) < 2 or len(days) < least:
            raise SourceError(f"This needs at least 2 markets with {least} shared days of prices.")
        return [row["sym"] for row, _, _ in kept], np.array([d * rm.DAY for d in days], dtype=float), np.array([[d[x] for d in by_day] for x in days])

    @staticmethod
    def _symbols(text: str, most: int) -> list[str]:
        return list(dict.fromkeys(clean_symbol(s) for s in re.split(r"[\s,]+", text.strip()) if s))[:most]

    @staticmethod
    def _amount(ask: Ask, key: str, label: str, first: str, low: float, high: float) -> float:
        value = number(ask.type_in(key, label, first, 20).replace(",", ""))
        if value is None or not low <= value <= high:
            # Keep going, so that every box is still on the page. `_checked` stops before any result is shown.
            ask.wrong.append(f"{label}: type a number from {low:g} to {high:g}.")
            return float(first)
        return value

    @staticmethod
    def _checked(ask: Ask) -> None:
        if ask.wrong:
            ask.problems += ask.wrong[1:]
            raise SourceError(ask.wrong[0])

    # --- One market ---

    async def show_trend(self, ask: Ask) -> Any:
        row, times, close = await self._own(ask, 60)
        last = close[-1]
        averages = {n: float(close[-n:].mean()) for n in (20, 50, 200) if len(close) >= n}
        r = rm.changes(close)
        year = rm.per_year(times)
        now_vol = float(r[-20:].std(ddof=1)) * math.sqrt(year)
        past_vol = rm.rolling(r, 20, lambda w: r[w].std(ddof=1)) * math.sqrt(year)
        calm = float((past_vol < now_vol).mean()) * 100
        above = sum(last > a for a in averages.values())
        word = "Up" if above == len(averages) else "Down" if above == 0 else "Mixed"
        recent = close[-min(year, len(close)):]
        rows = [{"name": f"{n}-day average", "value": a, "gap": (last / a - 1) * 100} for n, a in averages.items()]
        rows += [{"name": "Highest close in a year", "value": float(recent.max()), "gap": (last / float(recent.max()) - 1) * 100}, {"name": "Lowest close in a year", "value": float(recent.min()), "gap": (last / float(recent.min()) - 1) * 100}]
        steps = [(n, d) for n, d in (("1 week", 7), ("1 month", 30), ("3 months", 91), ("6 months", 182), ("1 year", 365)) if times[-1] - times[0] >= d * rm.DAY]
        moves = [{"name": n, "move": (last / float(close[np.searchsorted(times, times[-1] - d * rm.DAY, side="right") - 1]) - 1) * 100} for n, d in steps]
        return [
            cards([("Trend", word, "text", f"above {above} of {len(averages)} averages"), ("Last close", last, "price", row["src"]), ("Movement now", now_vol * 100, "percent", "a year"), ("Calmer days than now", calm, "percent", "of the past period")], title=row["name"]),
            table([col("name", "Compared with"), col("value", "Level", "price"), col("gap", "Last close is", "pct")], rows), table([col("name", "Over"), col("move", "Change", "pct")], moves),
        ], ["“Up” only means the price is above its averages, and “Down” that it is below them.", PAST]

    async def show_risk(self, ask: Ask) -> Any:
        row, times, close = await self._own(ask, 60)
        t = rm.tearsheet(times, close)
        pc = {k: v * 100 if v is not None else None for k, v in t.items()}
        year = rm.per_year(times)
        r = rm.changes(close)
        stamps = times.tolist()
        bench = ask.choose("bench", {"none": "None", "NIFTY": "Nifty 50", "SP500": "S&P 500", "BTC": "Bitcoin"}, label="Compare with")
        sections = [
            cards([("Total change", pc["total"], "pct", f"{datetime.fromtimestamp(stamps[0], timezone.utc):%d %b %Y} to now"), ("Change a year", pc["yearly"], "pct", ""), ("Movement a year", pc["volatility"], "percent", "volatility"),
                   ("Worst fall", pc["worst_fall"], "pct", "from a high to a low"), ("Longest time below a high", t["longest_below"], "count", "trading days"), ("Return per risk", t["sharpe"], "number", "Sharpe, no interest rate taken off"),
                   ("Return per fall", t["sortino"], "number", "Sortino"), ("Yearly change per worst fall", t["calmar"], "number", "Calmar"), ("Bad day", pc["var95"], "percent", "1 day in 20 loses more (VaR 95%)"),
                   ("Average of the bad days", pc["cvar95"], "percent", "expected shortfall"), ("Best day", pc["best"], "pct", ""), ("Worst day", pc["worst"], "pct", ""), ("Days that rose", pc["up_days"], "percent", "")], title=f"{row['name']} · {row['src']}"),
            lines([("Below the last high", [[a, float(b) * 100] for a, b in zip(stamps, rm.falls(close))])], title="Falls from the last high", unit="%", digits=1),
            lines([("Movement", [[a, float(b) * 100] for a, b in zip(stamps[20:], rm.rolling(r, 20, lambda w: r[w].std(ddof=1)) * math.sqrt(year))])], title="Movement a year, measured over 20 days", unit="%", digits=1),
        ]
        if bench not in ("none", row["sym"]):
            [pair] = await self.each(ask, self._together(ask, [row["sym"], bench], 90))
            if pair:
                _, days, prices = pair
                a, b = rm.changes(prices[:, 0]), rm.changes(prices[:, 1])
                beta = rm.rolling(a, 60, lambda w: np.cov(a[w], b[w])[0, 1] / b[w].var(ddof=1) if b[w].var() > 0 else 0.0)
                sections.append(lines([("Beta", [[x, float(y)] for x, y in zip(days[60:].tolist(), beta)])], title=f"Beta to {bench}, measured over 60 days (1 = moves as much)"))
        months: dict[int, Row] = {}
        labels = [datetime.fromtimestamp(x, timezone.utc) for x in stamps]
        ends = [i for i in range(len(labels)) if i + 1 == len(labels) or labels[i + 1].month != labels[i].month]
        for before, i in zip(ends, ends[1:]):
            months.setdefault(labels[i].year, {"year": str(labels[i].year)})[MONTHS[labels[i].month - 1]] = float(close[i] / close[before] - 1) * 100
        sections.append(table([col("year", "Year"), *[col(m, m, "pct") for m in MONTHS]], [months[y] for y in sorted(months, reverse=True)], title="Month by month (the newest month is not finished)"))
        return sections, [PAST, "Dividends are not included."]

    async def show_seas(self, ask: Ask) -> Any:
        row, times, close = await self._own(ask, 120)
        labels = [datetime.fromtimestamp(x, timezone.utc) for x in times.tolist()]
        r = rm.changes(close)
        years = (times[-1] - times[0]) / rm.DAY / 365

        def part(groups: list[int], names: list[str], first: str, title: str) -> Row:
            effect = rm.group_effect(r, np.array(groups))
            rows = [{"name": names[g], "mean": e["mean"] * 100, "up": e["up"] * 100, "count": e["count"], "t": e["t"], "say": "Stands out" if abs(e["t"]) >= 3 else "Could be chance"} for g, e in effect.items()]
            return table([col("name", first), col("mean", "Average day", "pct"), col("up", "Days that rose", "percent", 0), col("count", "Days", "count"), col("t", "Strength (t)", "number"), col("say", "Meaning")], rows, title=title)

        return [part([x.weekday() for x in labels[1:]], DAYS, "Day", "By day of the week"), part([x.month - 1 for x in labels[1:]], MONTHS, "Month", "By month")], [
            f"Based on {years:.1f} years of daily prices for {row['name']}. Each month was seen only about {max(1, round(years))} time(s), so the month table says very little.",
            "When many days and months are compared, some always look special by luck. That is why a strength of 3 is needed, not 2.", PAST]

    async def show_tsa(self, ask: Ask) -> Any:
        row, times, close = await self._own(ask, 120)
        r = rm.changes(close)
        limit = 1.96 / math.sqrt(len(r))
        moves, sizes = rm.autocorrelation(r), rm.autocorrelation(np.abs(r))
        ratio, z = rm.variance_ratio(close)
        root, _ = rm.unit_root(np.log(close))
        rows = [
            {"name": "Does one day's move hint at the next?", "value": moves[0], "say": "No clear link" if abs(moves[0]) < limit else "Moves often continue the next day" if moves[0] > 0 else "Moves often reverse the next day"},
            {"name": "Do big days come in groups?", "value": sizes[0], "say": "Yes, big moves follow big moves" if sizes[0] > limit else "No clear grouping"},
            {"name": "Do moves build up over 10 days? (1 = like chance)", "value": ratio, "say": "Like chance" if abs(z) < 1.96 else "Moves tended to continue" if ratio > 1 else "Moves tended to reverse"},
            {"name": "Does the price return to an average level?", "value": root, "say": "Yes, in this period" if root < -2.86 else "No sign of it"},
        ]
        return [table([col("name", "Question"), col("value", "Measured", "number", 3), col("say", "Answer")], rows, title=f"{row['name']}, {len(close)} days"),
                lines([("Moves", [[k + 1, v] for k, v in enumerate(moves)]), ("Size of moves", [[k + 1, v] for k, v in enumerate(sizes)])], title=f"Link between a day and the days after it (beyond ±{limit:.2f} is more than chance)", x="number")], [
            "These tests use one period only. A pattern that is there can disappear, and costs are not included.", PAST]

    async def show_pair(self, ask: Ask) -> Any:
        other = ask.type_in("with", "Compare with", "SILVER" if ask.symbol == "GOLD" else "NIFTY", 24)
        names, days, prices = await self._together(ask, [ask.symbol or "GOLD", clean_symbol(other)], 120)
        a, b = np.log(prices[:, 0]), np.log(prices[:, 1])
        slope = float(np.cov(a, b)[0, 1] / b.var(ddof=1))
        gap = a - slope * b
        gap = gap - gap.mean()
        z = gap / gap.std(ddof=1)
        root, half = rm.unit_root(gap)
        link = float(np.corrcoef(np.diff(a), np.diff(b))[0, 1])
        together = root < -3.34  # Engle-Granger 5% level for two markets; the plain Dickey-Fuller level would be too easy.
        stamps = days.tolist()
        return [
            cards([("Link between daily moves", link, "number", "1 = move together"), ("Ratio of moves", slope, "number", f"{names[0]} moves for 1 of {names[1]}"), ("Gap now", float(z[-1]), "signed", "in normal gaps (z-score)"),
                   ("Does the gap close?", "Yes, in this period" if together else "No proof", "text", f"test {root:.2f}, needs below −3.34"), ("Days to close half", half if together else None, "number", "")], title=f"{names[0]} and {names[1]}, {len(days)} shared days"),
            lines([("Gap", [[t, float(v)] for t, v in zip(stamps, z)])], title="Gap between the two, in normal gaps"),
            lines([(n, [[t, float(v)] for t, v in zip(stamps, prices[:, i] / prices[0, i] * 100)]) for i, n in enumerate(names)], title="Each starts at 100"),
        ], ["The ratio and the average gap use the whole period, so the chart looks better than it would have looked at the time. Check a pair on later prices before you trust it.", PAST]

    async def show_evts(self, ask: Ask) -> Any:
        symbol = ask.symbol or ""
        if symbol in await self._listed(ask):
            raise SourceError("There is no free history of Indian results dates, so this works for US companies only.")
        record = await self.companies.record(symbol)
        dates = [f["date"] for f in self.companies.filings(record) if f["form"] == "8-K" and "Results" in f["title"]]
        names, days, prices = await self._together(ask, [symbol, "SPY"], 150)
        place = [i for d in dates if (i := int(np.searchsorted(days, read.day_seconds(d))) - 1) >= 0 and days[min(i + 1, len(days) - 1)] - read.day_seconds(d) < 5 * rm.DAY]
        paths = rm.event_paths(rm.changes(prices[:, 0]), rm.changes(prices[:, 1]), sorted(set(place)))
        if len(paths) < 2:
            raise SourceError("There are fewer than 2 results days with enough prices around them.")
        x = list(range(-5, 11))
        recent = paths[-8:]
        after = (paths[:, -1] - paths[:, 4]) * 100
        return [
            cards([("Results days", len(paths), "count", "with prices before and after"), ("Average, day 0 to 10", float(after.mean()), "pct", "beyond the market"), ("Times it rose", float((after > 0).mean()) * 100, "percent", "")], title=names[0]),
            lines([("Average", [[d, float(v) * 100] for d, v in zip(x, paths.mean(axis=0))]), *([(f"Event {i + 1}", [[d, float(v) * 100] for d, v in zip(x, p)]) for i, p in enumerate(recent)] if len(recent) <= 7 else [])], title="Change beyond the market around results (day 0 = filing day)", x="number", unit="%", digits=1),
        ], [f"Only {len(paths)} events, so the average is uncertain. Many companies report after the market closes, and then the move shows on day 1.", "“Beyond the market” compares with the SPY fund, using the 120 days before each event.", PAST]

    # --- Lists of markets ---

    async def show_rank(self, ask: Ask) -> Any:
        text = ask.type_in("list", "Symbols (3 to 15, same market works best)", "RELIANCE TCS INFY HDFCBANK ICICIBANK SBIN ITC LT BHARTIARTL AXISBANK")
        symbols = self._symbols(text, 15)
        names, _, prices = await self._together(ask, symbols, rm.NEEDED_DAYS)
        if len(names) < 3:
            raise SourceError("Ranking needs at least 3 stocks with enough prices.")
        scores = rm.factor_scores(prices)
        total = rm.total_score(scores)
        rows = [{"rank": place + 1, "sym": names[i], "go": f"{names[i]} GP", "total": float(total[i]), **{k: float(v[i]) for k, v in scores.items()}} for place, i in enumerate(np.argsort(-total))]
        record = rm.score_record(prices)
        mean = float(np.mean(record)) if record else None
        t = mean / (float(np.std(record, ddof=1)) / math.sqrt(len(record))) if mean is not None and len(record) > 2 and np.std(record) > 0 else None
        return [
            table([col("rank", "#", "count"), col("sym", "Symbol", "go"), col("total", "Score", "signed"), col("momentum", "6-month rise", "signed"), col("trend", "Above its average", "signed"), col("calm", "Calm", "signed"), col("reversal", "Fell this month", "signed")], rows, title="Compared with each other"),
            cards([("Did the score work before?", "No proof" if t is None or t < 2 else "Some sign of it", "text", f"{len(record)} months checked"), ("Average link with the next month", mean, "signed", "1 = perfect, 0 = none"), ("Strength (t)", t, "number", "2 or more is needed")]),
        ], ["A score of +1 means clearly better than the others in this list on that measure, not a good investment.", "The check has few months and only companies you know today, which makes past results look better than they were.", PAST]

    async def show_port(self, ask: Ask) -> Any:
        text = ask.type_in("list", "Holdings with their share", "BTC 20, ETH 10, USDINR 70", 300)
        wanted: dict[str, float] = {}
        for item in [x for x in text.split(",") if x.strip()][:12]:
            words = item.split()
            share = number(words[1].rstrip("%")) if len(words) > 1 else 1.0
            if share is None or share <= 0 or len(words) > 2:
                raise SourceError("Write each holding as a symbol and its share, such as: NIFTY 60, GOLD 40")
            wanted[clean_symbol(words[0])] = wanted.get(clean_symbol(words[0]), 0) + share
        names, days, prices = await self._together(ask, list(wanted), 120)
        given = np.array([next((v for k, v in wanted.items() if k == n), 0.0) for n in names])
        if given.sum() <= 0:
            given = np.ones(len(names))
        given = given / given.sum()
        r = rm.changes(prices)
        cut = int(len(r) * 0.7)
        full, early = rm.covariance(r), rm.covariance(r[:cut])
        plans = {"Yours": lambda c: given, "Equal shares": lambda c: np.full(len(names), 1 / len(names)), "Equal risk": rm.risk_parity, "Lowest movement": rm.smallest_risk}
        weights = {n: f(full) for n, f in plans.items()}
        year = rm.per_year(days)
        rows = []
        for name, plan in plans.items():
            later = r[cut:] @ plan(early)
            fall = rm.falls(np.concatenate([[1.0], np.cumprod(1 + later)]))
            cutoff = np.quantile(later, 0.05)
            rows.append({"plan": name, "change": float(np.prod(1 + later) - 1) * 100, "vol": float(later.std(ddof=1)) * math.sqrt(year) * 100, "fall": float(fall.min()) * 100, "bad": -float(later[later <= cutoff].mean()) * 100})
        mine = r @ given
        stress = []
        for n in (1, 5, 20):
            loss, end = rm.worst_window(mine, n)
            stress.append({"name": f"Worst {n} day{'s' if n > 1 else ''} in this period", "loss": loss * 100, "when": days[end]})
        shares = rm.risk_shares(given, full)
        top = int(shares.argmax())
        corr = np.corrcoef(r, rowvar=False)
        stress.append({"name": f"{names[top]} falls 20% and the others follow as usual", "loss": float(sum(w * (-20 if i == top else -20 * corr[i, top] * r[:, i].std() / r[:, top].std()) for i, w in enumerate(given))), "when": None})
        return [
            table([col("sym", "Holding"), *[col(f"w{i}", n, "percent", 0) for i, n in enumerate(weights)], col("risk", "Share of your risk", "percent", 0)], [{"sym": s, **{f"w{j}": float(w[i]) * 100 for j, w in enumerate(weights.values())}, "risk": float(shares[i]) * 100} for i, s in enumerate(names)], title="Shares under each plan"),
            table([col("plan", "Plan"), col("change", "Change", "pct"), col("vol", "Movement a year", "percent", 1), col("fall", "Worst fall", "pct"), col("bad", "Average bad day", "percent")], rows, title=f"How each did in the last {len(r) - cut} days, with shares set before them"),
            table([col("name", "Stress"), col("loss", "Your portfolio", "pct"), col("when", "Ended", "day")], stress, title="Stress test of your shares"),
        ], ["Nothing is bought or sold here. Each market counts in its own currency, and costs and taxes are left out.", "These plans only spread risk. They do not know which market will rise.", PAST]

    # --- Calculators ---

    async def show_osb(self, ask: Ask) -> Any:
        plan = ask.choose("plan", {k: v[0] for k, v in rm.OPTION_PLANS.items()}, label="Strategy")
        price = self._amount(ask, "price", "Price now", "26000", 0.01, 1e7)
        vol = self._amount(ask, "vol", "Movement a year % (IV)", "14", 1, 300)
        days = self._amount(ask, "days", "Days left", "30", 1, 1000)
        step = self._amount(ask, "step", "Distance between strikes %", "2", 0.1, 30)
        rate = self._amount(ask, "rate", "Interest rate %", "6", 0, 30)
        lot = self._amount(ask, "lot", "Units in a lot", "1", 1, 1e6)
        self._checked(ask)
        p = rm.option_plan(plan, price, vol / 100, days / 365, rate / 100, step / 100)
        legs = [{"do": "Buy" if x["side"] > 0 else "Sell", "what": x["kind"].capitalize(), "strike": x["strike"], "premium": x["premium"]} for x in p["legs"]]
        best, worst = p["best"], p["worst"]
        return [
            table([col("do", "Do"), col("what", "What"), col("strike", "Strike", "price"), col("premium", "Model price", "price")], legs, title=rm.OPTION_PLANS[plan][0]),
            cards([("You pay" if p["cost"] >= 0 else "You receive", abs(p["cost"]) * lot, "price", "at the start"), ("Most you can win", "No limit" if best is None else best * lot, "price", ""), ("Most you can lose", "No limit" if worst is None else -worst * lot, "price", ""),
                   ("No win, no loss at", " and ".join(f"{e:,.2f}" for e in p["even"]) or "–", "text", ""), ("Chance of any profit", p["chance"] * 100, "percent", "in the model")]),
            lines([("Profit or loss", [[x, y * lot] for x, y in p["points"]])], title="Profit or loss on the last day, by price", x="number"),
        ], ["Prices come from the Black-Scholes formula, not from the market. Real premiums, margin, taxes and charges will differ.", "Selling options can lose far more than you receive. This is a calculator, not advice, and it places no order."]

    async def show_size(self, ask: Ask) -> Any:
        account = self._amount(ask, "account", "Money in the account", "100000", 1, 1e12)
        risk = self._amount(ask, "risk", "Most to lose on this trade %", "1", 0.01, 100)
        entry = self._amount(ask, "entry", "Buy at", "1500", 0.0001, 1e9)
        stop = self._amount(ask, "stop", "Sell if it falls to", "1450", 0, 1e9)
        win = self._amount(ask, "win", "Trades won %", "50", 0, 100)
        payoff = self._amount(ask, "payoff", "Average win divided by average loss", "1.5", 0.01, 100)
        if stop >= entry:
            ask.wrong.append("The price to sell at must be below the price to buy at.")
        self._checked(ask)
        s, k = rm.position_size(account, risk, entry, stop), rm.kelly(win / 100, payoff)
        return [
            cards([("Units", s["units"], "count", "limited by your money" if s["limited_by_cash"] else "limited by your risk"), ("Cost", s["value"], "price", ""), ("Loss at the stop", s["loss"], "price", f"{s['loss'] / account * 100:.2f}% of the account")], title="Size from your risk limit"),
            cards([("Kelly share", max(k, 0) * 100, "percent", "of the account" if k > 0 else "no edge, so nothing"), ("Half Kelly", max(k, 0) * 50, "percent", "often used instead"), ("Average result", win / 100 * payoff - (1 - win / 100), "signed", "for each 1 at risk")], title="Size from your past trades"),
        ], ["A price can jump past your stop, and then the loss is bigger.", "Kelly assumes that your win rate and payoff are exact and stay the same. From a few trades they are only guesses, so Kelly is usually too much.", "This is a calculator. It places no order."]

