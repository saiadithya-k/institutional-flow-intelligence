"""The commands of the Global Terminal. Each one returns sections that the page knows how to draw.

Command names and contents follow Terminal Zero by RitOnchain (MIT; see THIRD_PARTY_NOTICES.md).
"""

import asyncio
from collections.abc import Awaitable
from datetime import date, datetime, timedelta, timezone
import math
import re
from typing import Any

from app.core.exceptions import IFIException
from app.global_terminal import analytics as math_
from app.global_terminal import india
from app.global_terminal import public_data as read
from app.global_terminal.analytics import number, pct
from app.global_terminal.build import QUOTE, SOURCE, Ask, cards, col, lines, table
from app.global_terminal.company import Companies
from app.global_terminal.markets import COINS, KINDS, Markets, Row, clean_symbol
from app.global_terminal.research_panels import ResearchPanels
from app.global_terminal.sources import SOURCES, SourceClient, SourceError

FUNCTIONS: dict[str, tuple[str, str, bool]] = {  # code: (title, group, needs a symbol)
    "WEI": ("World equity indices", "Markets", False),
    "MON": ("My world watchlist", "Markets", False),
    "GP": ("Price chart", "Markets", True),
    "HP": ("Historical prices", "Markets", True),
    "IMAP": ("Market heat map", "Markets", False),
    "MOST": ("Most active, gainers and losers", "Markets", False),
    "EQS": ("Market screener", "Markets", False),
    "COMP": ("Compare, beta and correlation", "Markets", True),
    "FXC": ("Currencies", "Markets", False),
    "CMDTY": ("Commodities and metals", "Markets", False),
    "ECDR": ("Markets for companies not yet listed", "Markets", False),
    "BTMM": ("Money markets and policy rates", "Economy", False),
    "YCRV": ("Yield curves", "Economy", False),
    "WIRP": ("Odds on Fed decisions", "Economy", False),
    "ECST": ("Economy by country", "Economy", False),
    "ECO": ("Economic calendar and holidays", "Economy", False),
    "WETR": ("Weather for energy and crops", "Economy", False),
    "DES": ("Company description", "Companies", True),
    "CF": ("Company filings", "Companies", True),
    "CN": ("Company news", "Companies", True),
    "SI": ("Short sale volume", "Companies", True),
    "RADAR": ("Indian company announcements", "India", False),
    "CACT": ("Indian results dates, dividends and other events", "India", False),
    "TREND": ("Trend check", "Research", True),
    "RISK": ("Risk report", "Research", True),
    "SEAS": ("Calendar patterns", "Research", True),
    "TSA": ("Price behaviour tests", "Research", True),
    "PAIR": ("Two markets compared as a pair", "Research", True),
    "RANK": ("Rank a list of stocks", "Research", False),
    "PORT": ("Portfolio balance and stress test", "Research", False),
    "EVTS": ("What prices did around results", "Research", True),
    "OSB": ("Option strategy payoff", "Research", False),
    "SIZE": ("Position size", "Research", False),
    "CRYPTO": ("Crypto overview", "Crypto", False),
    "OMON": ("Crypto options", "Crypto", True),
    "N": ("Top news", "News", False),
    "ALRT": ("Price alerts", "Tools", False),
    "HOURS": ("Market hours and holidays", "Tools", False),
    "SRC": ("Data sources", "Tools", False),
    "HELP": ("Help", "Tools", False),
}
SHORTCUTS = {
    "GIP": "GP", "TOP": "N", "NEWS": "N", "BETA": "COMP", "CORR": "COMP", "FX": "FXC", "CAL": "ECO", "OPT": "OMON",
    "W": "MON", "WATCH": "MON", "?": "HELP", "BBXL": "HELP", "ALERTS": "ALRT",
    "INDIA": "RADAR", "DIVIDEND": "CACT", "SEASON": "SEAS", "PORTFOLIO": "PORT", "KELLY": "SIZE",
}
FIRST_SYMBOL = {"GP": "NIFTY", "HP": "NIFTY", "COMP": "NIFTY", "DES": "AAPL", "CF": "AAPL", "CN": "AAPL", "SI": "AAPL", "OMON": "BTC",
                "TREND": "NIFTY", "RISK": "NIFTY", "SEAS": "NIFTY", "TSA": "NIFTY", "PAIR": "GOLD", "EVTS": "AAPL"}
TRACKING = (
    "Rows marked Tracking come from Hyperliquid or Kraken xStocks. They follow the real asset but are not official exchange "
    "prices, and they can drift when the exchange is closed."
)
KIND_NAMES = {"stock": "Stock", "etf": "Fund", "index": "Index", "commodity": "Commodity", "fx": "Currency", "crypto": "Crypto", "preipo": "Not yet listed"}
_BROKEN = (KeyError, TypeError, ValueError, IndexError, AttributeError, ZeroDivisionError, StopIteration)


def parse_command(text: str) -> tuple[str, str | None]:
    """`NVDA DES`, `DES NVDA`, `ECO`, or only a symbol, which opens its chart."""
    words = [w for w in text.upper().replace("<GO>", " ").split() if w != "GO"][:12]
    codes = [(w, SHORTCUTS.get(w, w)) for w in words if w in FUNCTIONS or w in SHORTCUTS]
    symbols = [w for w in words if w not in FUNCTIONS and w not in SHORTCUTS]
    if len(codes) >= 2 and not symbols:  # Two command words: the first is a ticker, as in "HP DES".
        return codes[-1][1], codes[0][0]
    if not codes and not symbols:
        raise SourceError("Type a command such as NIFTY GP or ECO.")
    return (codes[0][1] if codes else "GP"), (clean_symbol(symbols[0]) if symbols else None)


class Panels(ResearchPanels):
    def __init__(self, *, client: SourceClient, markets: Markets, companies: Companies) -> None:
        self.client = client
        self.markets = markets
        self.companies = companies

    # --- Helpers ---

    async def get(self, ask: Ask, code: str, url: str, *, ttl: float, **options: Any) -> Any:
        ask.used.add(code)
        value, old = await self.client.fetch(code, url, is_owner=ask.is_owner, ttl=ttl, **options)
        ask.old = ask.old or old
        return value

    async def each(self, ask: Ask, *parts: Awaitable[Any]) -> list[Any]:
        """Run several reads. One that fails gives None and a message, and the others still show."""
        done = await asyncio.gather(*parts, return_exceptions=True)
        out = []
        for result in done:
            if isinstance(result, (SourceError, IFIException, TimeoutError)):
                ask.problems.append(str(result) or "A source did not answer in time.")
            elif isinstance(result, _BROKEN):
                ask.problems.append("A source sent an answer in a new format, so that part is missing.")
            elif isinstance(result, BaseException):
                raise result
            out.append(None if isinstance(result, BaseException) else result)
        return out

    async def quotes(self, ask: Ask) -> list[Row]:
        rows, problems = await self.markets.universe(is_owner=ask.is_owner, user_id=ask.user_id)
        ask.problems += problems
        ask.old = ask.old or any(r["old"] for r in rows)
        return [{**r, "go": f"{r['sym']} GP", "source": r["src"] + (" · Tracking" if r["tracking"] else ""),
                 "type": KIND_NAMES.get(r["kind"], r["kind"])} for r in rows]

    async def find(self, ask: Ask) -> Row:
        return await self.markets.resolve(ask.symbol or "NIFTY", is_owner=ask.is_owner, user_id=ask.user_id)

    async def run(self, code: str, ask: Ask) -> dict[str, Any]:
        if FUNCTIONS[code][2] and ask.symbol is None:
            ask.symbol = FIRST_SYMBOL[code]
        notes: list[str] = []
        try:
            sections, notes = await getattr(self, f"show_{code.lower()}")(ask)
        except (SourceError, IFIException, TimeoutError) as exc:
            sections = []
            ask.problems.insert(0, str(exc) or "A source did not answer in time.")
        except _BROKEN:
            sections = []
            ask.problems.insert(0, "The source sent an answer in a new format, so this page cannot show it.")
        if ask.old:
            notes.append("A source is not answering, so some values are the last ones it sent.")
        return {
            "code": code, "title": FUNCTIONS[code][0], "symbol": ask.symbol if FUNCTIONS[code][2] else None, "sections": sections,
            "choices": ask.choices, "inputs": ask.inputs, "notes": notes, "problems": list(dict.fromkeys(ask.problems)),
            "sources": sorted(SOURCES[c].name for c in ask.used), "as_of": ask.now,
        }

    # --- Markets ---

    async def show_wei(self, ask: Ask) -> Any:
        rows = [r for r in await self.quotes(ask) if r["kind"] == "index" or r["sym"] in ("EWJ", "EWY", "EWZ", "EWT")]
        return [table([*QUOTE, SOURCE], rows, empty="No index source is on. Open SRC to see why.")], [TRACKING]

    async def show_mon(self, ask: Ask) -> Any:
        by_symbol = {r["sym"]: r for r in await self.quotes(ask)}
        rows = []
        for symbol in ask.watch:
            row = by_symbol.get(symbol)
            if row is None:
                try:
                    row = await self.markets.resolve(symbol, is_owner=ask.is_owner, user_id=ask.user_id)
                except SourceError:
                    row = {"name": "Not found in the sources that are on", "src": "", "tracking": False}
            rows.append({**row, "sym": symbol, "go": f"{symbol} GP", "source": row["src"] + (" · Tracking" if row["tracking"] else "")})
        return [{"type": "watch", "symbols": ask.watch}, table([*QUOTE, SOURCE], rows, empty="Add a symbol above.")], [
            "This list is separate from your Institutional Activity watchlist, and it starts no surveillance.", TRACKING,
        ]

    async def show_gp(self, ask: Ask) -> Any:
        row = await self.find(ask)
        ask.symbol = row["sym"]
        daily = row["src"].startswith("Frankfurter")
        names = {"15m": "15 min", "1h": "1 hour", "4h": "4 hours", "1d": "1 day", "1w": "1 week"}
        interval = ask.choose("iv", {"1d": "1 day"} if daily else names, "1d", "Bars")
        over = ask.choose("over", {"sma": "SMA 20 and 50", "ema": "EMA 20 and 50", "bb": "Bollinger bands", "none": "None"}, label="On the chart")
        under = ask.choose("under", {"rsi": "RSI 14", "macd": "MACD", "none": "None"}, label="Below the chart")
        bars = await self.markets.candles(row, interval, is_owner=ask.is_owner)
        close = [b[4] for b in bars]
        extra: dict[str, list[float | None]] = {}
        if over in ("sma", "ema"):
            average = math_.sma if over == "sma" else math_.ema
            extra = {f"{over.upper()} 20": average(close, 20), f"{over.upper()} 50": average(close, 50)}
        elif over == "bb":
            extra["Upper band"], extra["Lower band"] = math_.bollinger(close)
        lower: dict[str, list[float | None]] = {}
        if under == "rsi":
            lower = {"RSI 14": math_.rsi(close)}
        elif under == "macd":
            lower["MACD"], lower["Signal"] = math_.macd(close)
        keep = 300  # Averages above use the whole history, so the first bars shown are already correct.
        unit = {"INR": "₹", "USD": "$"}.get(row.get("currency", ""), "")
        chart = {
            "type": "candles", "title": f"{row['name']} ({row['sym']})", "bars": bars[-keep:], "unit": unit, "line_only": daily,
            "over": [{"label": k, "values": v[-keep:]} for k, v in extra.items()],
            "under": [{"label": k, "values": v[-keep:]} for k, v in lower.items()], "under_kind": under,
        }
        head = cards(
            [
                ("Last", row["last"], "price", row["src"] + (" · Tracking price" if row["tracking"] else "")),
                ("Change", row["chg"], "pct", ""), ("24h volume", row.get("vol"), "money", ""), ("Open interest", row.get("oi"), "money", ""),
                ("Funding per hour", row["funding"] * 100 if row.get("funding") is not None else None, "pct4", "paid by longs when positive"),
            ]
        )
        notes = ["Indicators describe past prices. They do not predict the next move."]
        return [head, chart], notes + ([TRACKING] if row["tracking"] else [])

    async def show_hp(self, ask: Ask) -> Any:
        row = await self.find(ask)
        ask.symbol = row["sym"]
        bars = await self.markets.candles(row, "1d", is_owner=ask.is_owner)
        rows = [
            {"day": b[0], "open": b[1], "high": b[2], "low": b[3], "close": b[4], "vol": b[5] or None, "chg": pct(b[4], bars[i - 1][4]) if i else None}
            for i, b in enumerate(bars)
        ][::-1]
        names = [("open", "Open"), ("high", "High"), ("low", "Low"), ("close", "Close")]
        columns = [col("day", "Date", "day"), *[col(k, n, "price") for k, n in names], col("chg", "Change", "pct"), col("vol", "Volume", "big")]
        return [table(columns, rows, title=f"{row['name']} · {row['src']}", limit=750)], [TRACKING] if row["tracking"] else []

    async def show_imap(self, ask: Ask) -> Any:
        which = ask.choose("tab", {"stock": "Stocks", "all": "All markets", "crypto": "Crypto"})
        rows = [r for r in await self.quotes(ask) if (r["vol"] or 0) > 0 and r["chg"] is not None]
        rows = [r for r in rows if (r["kind"] == which if which != "all" else r["kind"] != "crypto")]
        rows.sort(key=lambda r: -r["vol"])
        items = [{"label": r["sym"], "name": r["name"], "value": round(r["chg"], 2), "size": math.sqrt(r["vol"]), "go": r["go"]} for r in rows[:70]]
        return [{"type": "heat", "title": "", "items": items, "empty": "Needs Hyperliquid, Kraken or Binance. Open SRC to see why it is off."}], [
            "A bigger box means more trading in 24 hours. The colour shows the price change.", TRACKING,
        ]

    async def show_most(self, ask: Ask) -> Any:
        mode = ask.choose("tab", {"active": "Most active", "gain": "Top gainers", "lose": "Top losers", "crypto": "Crypto"})
        kinds = ("crypto",) if mode == "crypto" else ("stock", "etf")
        rows = [r for r in await self.quotes(ask) if r["kind"] in kinds and r["chg"] is not None]
        sort = {"gain": "-chg", "lose": "chg"}.get(mode, "-vol")
        return [table([*QUOTE, col("vol", "24h volume", "money"), SOURCE], rows, sort=sort, limit=50)], [TRACKING]

    async def show_eqs(self, ask: Ask) -> Any:
        kind = ask.choose("kind", {"all": "All", "stock": "Stocks", "etf": "Funds", "index": "Indices", "commodity": "Commodities", "fx": "Currencies", "crypto": "Crypto"})
        text = ask.type_in("expr", "Filter", "chg > 1%", 500)
        every = [{**r, "chg": r["chg"] / 100 if r["chg"] is not None else None, "price": r["last"], "change": r["chg"],
                  "funding_year": r["funding"] * 24 * 365 * 100 if r.get("funding") is not None else None,
                  "funding": r["funding"] * 24 * 365 if r.get("funding") is not None else None} for r in await self.quotes(ask)]
        rows = [r for r in every if kind in ("all", r["kind"])]
        try:
            matches = math_.compile_filter(text, {"price", "chg", "vol", "oi", "funding"})
        except math_.FilterError as exc:
            raise SourceError(str(exc)) from None
        shown = [r for r in rows if matches(r)]
        columns = [col("sym", "Symbol", "go"), col("name", "Name"), col("type", "Type"), col("price", "Last", "price"), col("change", "Change", "pct"),
                   col("vol", "24h volume", "money"), col("oi", "Open interest", "money"), col("funding_year", "Funding a year", "pct"), SOURCE]
        return [table(columns, shown, title=f"{len(shown)} of {len(rows)} markets", sort="-vol")], [
            "Fields: price, chg, vol, oi, funding. Join rules with and, or and brackets. Example: chg > 3% and vol > 5e6", TRACKING,
        ]

    async def show_comp(self, ask: Ask) -> Any:
        days = int(ask.choose("days", {"90": "3 months", "180": "6 months", "365": "1 year"}, "365", "Period"))
        typed = ask.type_in("list", "Symbols", f"{ask.symbol} SP500 GOLD BTC" if ask.symbol != "BTC" else "BTC NIFTY SP500 GOLD")
        symbols = list(dict.fromkeys(clean_symbol(s) for s in re.split(r"[\s,]+", typed.strip()) if s))[:8]
        since = ask.now.timestamp() - days * 86400

        async def one(symbol: str) -> tuple[Row, list[tuple[float, float]]]:
            row = await self.markets.resolve(symbol, is_owner=ask.is_owner, user_id=ask.user_id)
            return row, [(b[0], b[4]) for b in await self.markets.candles(row, "1d", is_owner=ask.is_owner) if b[0] >= since]

        found = [f for f in await self.each(ask, *(one(s) for s in symbols)) if f and len(f[1]) > 5]
        if not found:
            raise SourceError("None of these symbols has enough daily prices.")
        rows, grid = [], []
        for row, series in found:
            # A market that is closed at weekends has about 252 days a year, one that never closes has 365.
            per_year = 365 if (len(series) - 1) / max((series[-1][0] - series[0][0]) / 86400, 1) > 0.9 else 252
            values = math_.stats(series, per_year)
            beta, _ = math_.beta(series, found[0][1])
            rows.append({"sym": row["sym"], "go": f"{row['sym']} GP", "since": series[0][0], "beta": beta, "sharpe": values["sharpe"],
                         **{k: values[k] * 100 if values[k] is not None else None for k in ("total_return", "volatility", "max_drawdown", "var95")}})
            grid.append({"sym": row["sym"], **{other["sym"]: math_.beta(series, points)[1] for other, points in found}})
        chart = lines([(row["sym"], [[t, v / series[0][1] * 100] for t, v in series]) for row, series in found], title="Each starts at 100")
        columns = [col("sym", "Symbol", "go"), col("since", "Since", "day"), col("total_return", "Return", "pct"), col("volatility", "Volatility a year", "percent"),
                   col("sharpe", "Return per risk (Sharpe)", "number"), col("max_drawdown", "Worst fall", "pct"), col("var95", "Bad day (VaR 95%)", "percent"), col("beta", f"Beta to {found[0][0]['sym']}", "number")]
        matrix = table([col("sym", ""), *[col(r["sym"], r["sym"], "corr") for r, _ in found]], grid, title="Correlation of daily changes (1 = move together, -1 = opposite)")
        return [chart, table(columns, rows), matrix], [
            "Calculated from daily closing prices, in each market's own currency. Beta and correlation use only the days both markets have.",
            "Sharpe here does not subtract an interest rate. Past results do not predict future ones.",
        ]

    async def show_fxc(self, ask: Ask) -> Any:
        mode = ask.choose("tab", {"cross": "Cross rates", "live": "Live majors", "all": "All currencies", "convert": "Converter"})
        if mode == "live":
            rows = [r for r in await self.quotes(ask) if r["kind"] == "fx" or r["sym"] == "DXY"]
            return [table([col("sym", "Pair", "go"), col("name", "Name"), col("bid", "Bid", "price"), col("ask", "Ask", "price"), col("last", "Last", "price"), col("chg", "Change", "pct"), SOURCE], rows)], []
        if mode == "all":
            [wide] = await self.each(ask, self.get(ask, "ERAPI", "https://open.er-api.com/v6/latest/USD", ttl=3600))
            if wide and isinstance(wide.get("rates"), dict):
                rows = [{"code": c, "per": v, "inverse": 1 / v} for c, r in sorted(wide["rates"].items()) if (v := number(r))]
                return [table([col("code", "Currency"), col("per", "Per 1 USD", "price"), col("inverse", "USD per 1", "price")], rows)], ["Daily rates by ExchangeRate-API (www.exchangerate-api.com)."]
        answer = await self.get(ask, "FRANKFURTER", "https://api.frankfurter.dev/v1/latest", ttl=3600, params={"base": "USD"})
        rates = {"USD": 1.0, **{c: float(v) for c, v in answer["rates"].items()}}
        note = [f"European Central Bank reference rates for {answer['date']}."]
        if mode == "all":
            rows = [{"code": c, "per": v, "inverse": 1 / v} for c, v in sorted(rates.items())]
            return [table([col("code", "Currency"), col("per", "Per 1 USD", "price"), col("inverse", "USD per 1", "price")], rows)], note
        if mode == "cross":
            major = [c for c in ("INR", "USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "CNY", "SGD") if c in rates]
            rows = [{"one": f"1 {a}", **{b: rates[b] / rates[a] for b in major}} for a in major]
            return [table([col("one", ""), *[col(c, c, "price") for c in major]], rows)], note
        names = {c: c for c in sorted(rates)}
        base, quote = ask.choose("from", names, "USD", "From"), ask.choose("to", names, "INR", "To")
        amount = number(ask.type_in("amt", "Amount", "1000", 20).replace(",", ""))
        if amount is None:
            raise SourceError("Type the amount as a number.")
        sections = [cards([(f"{amount:,.2f} {base} in {quote}", amount * rates[quote] / rates[base], "price", f"1 {base} = {rates[quote] / rates[base]:.4f} {quote}")])]
        if base != quote:
            [history] = await self.each(ask, self.markets.fx_history(base, quote, 365))
            sections.append(lines([(f"{base}/{quote}", [list(p) for p in history or []])], title="One year", digits=4))
        return sections, note

    async def show_cmdty(self, ask: Ask) -> Any:
        rows = [r for r in await self.quotes(ask) if r["kind"] == "commodity"]
        units = {"GOLD": "troy oz", "SILVER": "troy oz", "PLATINUM": "troy oz", "PALLADIUM": "troy oz", "COPPER": "lb", "CL": "barrel", "BRENTOIL": "barrel",
                 "NATGAS": "MMBtu", "HO": "gallon", "ALUMINIUM": "tonne", "URANIUM": "lb"}
        for r in rows:
            r["unit"] = f"$ per {units[r['sym']]}" if r["sym"] in units else ""
        names = [("XAU", "Gold"), ("XAG", "Silver"), ("XPT", "Platinum"), ("XPD", "Palladium")]
        spot = await self.each(ask, *(self.get(ask, "GOLDAPI", f"https://api.gold-api.com/price/{code}", ttl=60) for code, _ in names))
        metals = [{"name": n, "ounce": p, "gram": p / 31.1034768} for (_, n), s in zip(names, spot) if s and (p := number(s.get("price")))]
        return [
            table([*QUOTE, col("unit", "Unit"), SOURCE], rows, empty="Needs Hyperliquid. Open SRC to see why it is off.", sort="-vol"),
            table([col("name", "Metal"), col("ounce", "$ per troy oz", "price"), col("gram", "$ per gram", "price")], metals, title="Spot metals (gold-api.com)"),
        ], [TRACKING]

    async def show_ecdr(self, ask: Ask) -> Any:
        rows = [r for r in await self.quotes(ask) if r["kind"] == "preipo"]
        return [table([*QUOTE, col("vol", "24h volume", "money"), col("oi", "Open interest", "money"), SOURCE], rows, empty="Needs Hyperliquid, or nothing is trading now.")], [
            "These are traders' bets on a future share price. They are not shares, and the price can be far from the real listing price.",
        ]

    # --- Economy ---

    async def _newyork(self, ask: Ask) -> list[Row]:
        rates = (await self.get(ask, "NYFED", "https://markets.newyorkfed.org/api/rates/all/latest.json", ttl=600))["refRates"]
        return [{"type": r["type"], "rate": number(r["percentRate"]), "vol": (number(r.get("volumeInBillions")) or 0) * 1e9 or None, "date": r["effectiveDate"]}
                for r in rates if number(r.get("percentRate")) is not None]

    async def _policy_rates(self, ask: Ask) -> list[Row]:
        url = "https://stats.bis.org/api/v1/data/WS_CBPOL/D./all"
        return read.read_policy_rates(await self.get(ask, "BIS", url, ttl=3600, params={"lastNObservations": 1, "format": "sdmx-json"}))

    async def _upcoming_auctions(self, ask: Ask) -> list[Row]:
        answer = await self.get(ask, "TREASURYDIRECT", "https://www.treasurydirect.gov/TA_WS/securities/upcoming", ttl=3600, params={"format": "json"})
        return sorted(({"date": str(a["auctionDate"])[:10], "type": a.get("securityType"), "term": a.get("securityTerm"), "amount": number(a.get("offeringAmount"))} for a in answer),
                      key=lambda a: a["date"])

    async def show_btmm(self, ask: Ask) -> Any:
        mode = ask.choose("tab", {"banks": "Policy rates", "us": "US funding", "auctions": "Treasury auctions"})
        if mode == "banks":
            async def canada() -> Any:
                j = await self.get(ask, "BOC", "https://www.bankofcanada.ca/valet/observations/V39079/json", ttl=3600, params={"recent": 1})
                return number(j["observations"][-1]["V39079"]["v"]), j["observations"][-1]["d"]

            async def norway() -> Any:
                j = await self.get(ask, "NORGES", "https://data.norges-bank.no/api/data/IR/B.KPRA.SD.R", ttl=3600, params={"format": "sdmx-json", "lastNObservations": 1})
                return math_.parse_sdmx(j)[0]["obs"][-1][::-1]

            async def brazil() -> Any:
                j = await self.get(ask, "BCB", "https://api.bcb.gov.br/dados/serie/bcdata.sgs.432/dados/ultimos/1", ttl=3600, params={"formato": "json"})
                return number(j[0]["valor"]), j[0]["data"]

            rates, ca, no, br = await self.each(ask, self._policy_rates(ask), canada(), norway(), brazil())
            direct = [(n, v[0], "percent", v[1]) for n, v in (("Canada", ca), ("Norway", no), ("Brazil (Selic)", br)) if v]
            return [table([col("name", "Economy"), col("rate", "Policy rate", "percent"), col("date", "As of")], rates or [], title="Central bank policy rates (BIS)"), cards(direct, title="Straight from the central bank")], []
        if mode == "us":
            async def sofr() -> Any:
                j = await self.get(ask, "NYFED", "https://markets.newyorkfed.org/api/rates/secured/sofr/last/250.json", ttl=3600)
                return sorted([read.day_seconds(r["effectiveDate"]), float(r["percentRate"])] for r in j["refRates"])

            async def debt() -> Any:
                j = await self.get(ask, "FISCAL", "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/debt_to_penny", ttl=3600,
                                   params={"sort": "-record_date", "page[size]": 1})
                return j["data"][0]

            rates, history, owed = await self.each(ask, self._newyork(ask), sofr(), debt())
            sections = [table([col("type", "Rate"), col("rate", "Value", "percent"), col("vol", "Volume", "money"), col("date", "Date")], rates or []), lines([("SOFR", history or [])], title="SOFR, one year", unit="%")]
            return [cards([("US government debt", number(owed["tot_pub_debt_out_amt"]), "money", owed["record_date"])] if owed else []), *sections], []

        async def results() -> Any:
            j = await self.get(ask, "FISCAL", "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query", ttl=3600,
                               params={"sort": "-auction_date", "page[size]": 40, "filter": f"auction_date:lte:{ask.now.date()}"})
            return [{"date": r["auction_date"], "type": r["security_type"], "term": r["security_term"], "cover": number(r.get("bid_to_cover_ratio")), "amount": number(r.get("offering_amt")),
                     "yield": number(r.get("high_yield")) or number(r.get("high_investment_rate")) or number(r.get("high_discnt_rate"))} for r in j["data"]]

        ahead, past = await self.each(ask, self._upcoming_auctions(ask), results())
        base = [col("date", "Date"), col("type", "Type"), col("term", "Term"), col("amount", "Size", "money")]
        return [table(base, ahead or [], title="Coming up"), table([*base, col("yield", "Yield", "percent", 3), col("cover", "Bids per $1 sold", "number")], past or [], title="Results")], []

    async def show_ycrv(self, ask: Ask) -> Any:
        async def us() -> Any:
            days: dict[str, dict[str, float]] = {}
            for year in (ask.now.year - 1, ask.now.year):
                url = f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all"
                try:
                    text = await self.get(ask, "TREASURY", url, ttl=7200, text=True,
                                          params={"type": "daily_treasury_yield_curve", "field_tdr_date_value": year, "_format": "csv"})
                    days.update(read.read_treasury(text))
                except SourceError:  # The new year's file can be missing in the first days of January.
                    if not days:
                        raise
            return sorted(days.items())

        async def euro() -> Any:
            keys = "+".join(f"SR_{t}" for t in read.EURO_TENORS)
            url = f"https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.{keys}"
            return read.read_euro_curve(await self.get(ask, "ECB", url, ttl=3600, params={"lastNObservations": 1, "format": "jsondata"}))

        american, european = await self.each(ask, us(), euro())
        grid = [0.25 * 1.08**i for i in range(63) if 0.25 * 1.08**i <= 30] + [30.0]
        curves, rows, spreads = [], {}, []
        if american:
            latest_day, latest = american[-1]

            def before(days: int) -> tuple[str, dict[str, float]] | None:
                limit = (date.fromisoformat(latest_day) - timedelta(days=days)).isoformat()
                return next((d for d in reversed(american) if d[0] <= limit), None)

            for name, item in (("US now", american[-1]), ("US a month ago", before(30)), ("US a year ago", before(365))):
                if item:
                    xs, ys = [read.TREASURY_TENORS[t] for t in item[1]], list(item[1].values())
                    curves.append((name, [[x, y] for x, y in zip(grid, math_.curve_at(xs, ys, grid))]))
            for tenor, rate in latest.items():
                rows[read.TREASURY_TENORS[tenor]] = {"tenor": tenor.replace(" Yr", "Y").replace(" Mo", "M"), "us": rate}
            for name, long, short in (("10 years minus 2 years", "10 Yr", "2 Yr"), ("10 years minus 3 months", "10 Yr", "3 Mo")):
                if long in latest and short in latest:
                    spreads.append((name, round(latest[long] - latest[short], 2), "signed", "Below zero has often come before a US recession" if latest[long] < latest[short] else f"US, {latest_day}"))
        if european and len(european[1]) > 1:
            xs, ys = [read.EURO_TENORS[t] for t in european[1]], list(european[1].values())
            curves.append(("Euro area (AAA)", [[x, y] for x, y in zip(grid, math_.curve_at(xs, ys, grid))]))
            for tenor, rate in european[1].items():
                rows.setdefault(read.EURO_TENORS[tenor], {"tenor": tenor})["euro"] = rate
        return [cards(spreads), lines(curves, x="years", unit="%"), table([col("tenor", "Time to repay"), col("us", "US", "percent"), col("euro", "Euro area", "percent")], [rows[k] for k in sorted(rows)])], [
            "US Treasury par yields and ECB curve for AAA government bonds. The line between the published points is smoothed.",
        ]

    async def show_wirp(self, ask: Ask) -> Any:
        async def manifold() -> Any:
            return await self.get(ask, "MANIFOLD", "https://api.manifold.markets/v0/search-markets", ttl=300, params={"term": "Federal Reserve rate", "limit": 20, "filter": "open", "sort": "liquidity"})

        rates, markets = await self.each(ask, self._newyork(ask), manifold())
        now = next((r for r in rates or [] if r["type"] == "EFFR"), None)
        rows = [{"title": read.plain(m["question"]), "url": read.web_url(m["url"]), "odds": p * 100, "ends": m["closeTime"] / 1000 if m.get("closeTime") else None}
                for m in markets or [] if m.get("outcomeType") == "BINARY" and (p := number(m.get("probability"))) is not None]
        return [cards([("Fed funds rate now", now["rate"], "percent", now["date"])] if now else []), table([col("title", "Question", "link"), col("odds", "Yes", "percent", 0), col("ends", "Closes", "day")], rows)], [
            "Manifold uses play money, so treat these as opinions, not forecasts. Polymarket and Kalshi are left out because Terminal Zero reports them as blocked in some countries.",
        ]

    WORLD = {"gdp": ("NY.GDP.MKTP.KD.ZG", "GDP growth", "pct"), "cpi": ("FP.CPI.TOTL.ZG", "Inflation", "percent"), "jobless": ("SL.UEM.TOTL.ZS", "Unemployment", "percent"),
             "debt": ("GC.DOD.TOTL.GD.ZS", "Government debt, % of GDP", "percent"), "account": ("BN.CAB.XOKA.GD.ZS", "Current account, % of GDP", "pct"),
             "size": ("NY.GDP.MKTP.CD", "GDP", "money"), "person": ("NY.GDP.PCAP.CD", "GDP per person", "money")}
    IMF = {"NGDP_RPCH": "Real GDP growth, %", "PCPIPCH": "Inflation, %", "LUR": "Unemployment, %", "GGXWDG_NGDP": "Government debt, % of GDP", "BCA_NGDPD": "Current account, % of GDP"}

    async def _world_bank(self, ask: Ask, path: str, **params: Any) -> list[Row]:
        answer = await self.get(ask, "WORLDBANK", f"https://api.worldbank.org/v2/country{path}", ttl=86400, params={"format": "json", "per_page": 400, **params})
        return (answer[1] if len(answer) > 1 else None) or []

    async def show_ecst(self, ask: Ask) -> Any:
        mode = ask.choose("tab", {"one": "One country", "world": "All countries", "us": "US data", "eu": "EU inflation", "cli": "Leading indicators"})
        if mode == "us":
            return await self._us_data(ask)
        if mode == "eu":
            answer = await self.get(ask, "EUROSTAT", "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr", ttl=86400, params={"coicop18": "TOTAL", "unit": "RCH_A", "lastTimePeriod": 1})
            period, rows = read.read_eurostat(answer)
            return [table([col("name", "Country"), col("value", "Yearly inflation", "percent", 1)], rows, title=period)], ["Source: Eurostat (HICP, all items)."]
        if mode == "cli":
            start = (ask.now - timedelta(days=400)).strftime("%Y-%m")
            url = "https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_CLI,4.1/USA+GBR+DEU+FRA+ITA+ESP+JPN+KOR+CHN+IND+BRA+MEX+CAN+AUS+TUR+ZAF+IDN+G20.M.LI...AA...H"
            series = math_.parse_sdmx(await self.get(ask, "OECD", url, ttl=86400, params={"startPeriod": start, "format": "jsondata"}))
            rows = [{"name": s["label"]["REF_AREA"], "value": s["obs"][-1][1], "move": s["obs"][-1][1] - s["obs"][-4][1] if len(s["obs"]) > 3 else None, "month": s["obs"][-1][0],
                     "trend": [v for _, v in s["obs"]]} for s in series if s["obs"]]
            return [table([col("name", "Economy"), col("value", "Index", "number"), col("move", "Change in 3 months", "signed"), col("trend", "Trend", "spark"), col("month", "Month")], rows, sort="-value")], [
                "OECD leading indicators. 100 is the long-term average. Above 100 and rising points to faster growth ahead."]
        listed, *latest = await self.each(ask, self._world_bank(ask, ""), *(self._world_bank(ask, f"/all/indicator/{code}", mrv=1) for code, _, _ in self.WORLD.values()))
        countries = [c for c in listed or [] if (c.get("region") or {}).get("value") not in (None, "Aggregates")]
        if not countries:
            raise SourceError("The World Bank country list could not be loaded.")
        values = {key: {r["countryiso3code"]: (number(r["value"]), r["date"]) for r in rows or [] if r.get("value") is not None} for key, rows in zip(self.WORLD, latest)}
        if mode == "world":
            rows = [{"name": c["name"], "region": c["region"]["value"], **{k: values[k].get(c["id"], (None,))[0] for k in self.WORLD}} for c in countries]
            return [table([col("name", "Country"), col("region", "Region"), *[col(k, n, kind, 1) for k, (_, n, kind) in self.WORLD.items()]], rows, sort="-size")], ["World Bank, latest year each country has reported."]
        names = {c["id"]: c["name"] for c in sorted(countries, key=lambda c: c["name"])}
        country = ask.choose("cc", names, "IND" if "IND" in names else None, "Country")
        short = next(c["iso2Code"] for c in countries if c["id"] == country)
        outlook, growth, prices, rates = await self.each(
            ask, self._imf(ask, country), self._world_bank(ask, f"/{country}/indicator/{self.WORLD['gdp'][0]}"), self._world_bank(ask, f"/{country}/indicator/{self.WORLD['cpi'][0]}"), self._policy_rates(ask),
        )
        facts = [(n, *([values[k][country][0], kind, values[k][country][1]] if country in values[k] else [None, kind, ""])) for k, (_, n, kind) in self.WORLD.items()]
        policy = next((r for r in rates or [] if r["code"] == short), None)
        history = [(name, sorted([read.day_seconds(f"{r['date']}-07-01"), float(r["value"])] for r in rows or [] if r.get("value") is not None)) for name, rows in (("GDP growth", growth), ("Inflation", prices))]
        sections = [cards([*facts, ("Policy rate", policy["rate"], "percent", policy["date"]) if policy else None], title=names[country]), lines(history, title="History", unit="%", digits=1)]
        if outlook:
            years, rows = outlook
            sections.append(table([col("name", "IMF forecast"), *[col(y, y, "number", 1) for y in years]], rows, title="IMF World Economic Outlook"))
        return sections, ["World Bank figures are yearly and can be a year or more old. IMF numbers for this year and later are forecasts."]

    async def _imf(self, ask: Ask, country: str) -> Any:
        answers = await asyncio.gather(*(self.get(ask, "IMF", f"https://www.imf.org/external/datamapper/api/v1/{code}/{country}", ttl=7 * 86400) for code in self.IMF))
        years = [str(y) for y in range(ask.now.year - 1, ask.now.year + 5)]
        rows = []
        for (code, name), answer in zip(self.IMF.items(), answers):
            found = ((answer.get("values") or {}).get(code) or {}).get(country) or {}
            rows.append({"name": name, **{y: number(found.get(y)) for y in years}})
        years = [y for y in years if any(r[y] is not None for r in rows)]
        return (years, rows) if years else None

    async def _us_data(self, ask: Ask) -> Any:
        wanted = {"CUSR0000SA0": ("Inflation (CPI), year over year", 12, True, "%"), "CUSR0000SA0L1E": ("Inflation without food and energy", 12, True, "%"), "LNS14000000": ("Unemployment rate", 0, False, "%"),
                  "CES0000000001": ("New jobs in the month, thousands", 1, False, ""), "CES0500000003": ("Hourly pay, year over year", 12, True, "%")}
        answer = await self.get(ask, "BLS", "https://api.bls.gov/publicAPI/v1/timeseries/data/", ttl=12 * 3600,
                                post={"seriesid": list(wanted), "startyear": str(ask.now.year - 9), "endyear": str(ask.now.year)})
        if answer.get("status") != "REQUEST_SUCCEEDED":
            raise SourceError("The US Bureau of Labor Statistics refused the request. It allows 25 free requests a day.")
        raw = read.read_bls(answer)
        rows, charts = [], []
        for code, (name, months, percent, unit) in wanted.items():
            series = read.change_over(raw.get(code, []), months, percent=percent) if months else raw.get(code, [])
            if len(series) > 1:
                rows.append({"name": name, "value": series[-1][1], "before": series[-2][1], "month": series[-1][0][:7], "trend": [v for _, v in series[-36:]]})
                if unit:
                    charts.append((name, read.series_points(series)))
        return [table([col("name", "Number"), col("value", "Latest", "number"), col("before", "Previous", "number"), col("trend", "3 years", "spark"), col("month", "Month")], rows), lines(charts, unit="%", digits=1)], [
            "Source: US Bureau of Labor Statistics. More US series are on the Fundamentals page when a free FRED key is set."]

    async def show_eco(self, ask: Ask) -> Any:
        fed, ecb = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"

        async def page(code: str, url: str, reader: Any, *more: str) -> list[Row]:
            return reader(await self.get(ask, code, url, ttl=12 * 3600, text=True), *more)

        async def auctions() -> list[Row]:
            return [{"date": a["date"], "time": "", "area": "US", "title": f"Treasury auction: {a['term']} {a['type']}", "src": "US Treasury", "url": "https://www.treasurydirect.gov/auctions/upcoming/"} for a in await self._upcoming_auctions(ask)]

        *parts, holidays = await self.each(
            ask, page("FED", fed, read.read_fomc), page("ECB", ecb, read.read_ecb_meetings),
            page("BOE", "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates", read.read_boe_meetings),
            page("BEA", "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics", read.read_ics, "BEA", "US", "https://www.bea.gov/news/schedule"),
            page("BLS", "https://www.bls.gov/schedule/news_release/bls.ics", read.read_ics, "BLS", "US", "https://www.bls.gov/schedule/"),
            auctions(), self.get(ask, "NAGER", "https://date.nager.at/api/v3/NextPublicHolidaysWorldwide", ttl=3600),
        )
        events = read.upcoming([e for p in parts for e in p or []], ask.now.date())
        days = [{"date": h["date"], "country": h["countryCode"], "name": h["name"]} for h in holidays or []]
        columns = [col("date", "Date"), col("time", "Time"), col("area", "Area"), col("title", "Event", "link"), col("src", "Source")]
        return [table(columns, events, title="Coming up"), table([col("date", "Date"), col("country", "Country"), col("name", "Holiday")], days, title="Public holidays in the next 7 days")], [
            "Dates come from the official schedules of the US, euro area and UK. Official Indian release dates have no free feed, so they are missing here.",
        ]

    async def show_wetr(self, ask: Ask) -> Any:
        mode = ask.choose("tab", {"crops": "Crop regions", "energy": "Energy demand (US)"})
        places = {"crops": [("Punjab, India (wheat)", 30.9, 75.85), ("Maharashtra, India (cotton)", 20.9, 77.75), ("Iowa, US (corn)", 41.6, -93.6), ("Kansas, US (wheat)", 37.69, -97.34),
                            ("Mato Grosso, Brazil (soy)", -15.6, -56.1), ("Kharkiv, Ukraine (wheat)", 49.99, 36.23), ("New South Wales, Australia (wheat)", -33.87, 147.2)],
                  "energy": [("New York", 40.71, -74.01), ("Chicago", 41.88, -87.63), ("Houston", 29.76, -95.37), ("Atlanta", 33.75, -84.39), ("Boston", 42.36, -71.06), ("Dallas", 32.78, -96.8)]}[mode]
        want = {"daily": "temperature_2m_mean,temperature_2m_max,temperature_2m_min,precipitation_sum", "forecast_days": 14, "timezone": "UTC"}
        answers = await self.each(ask, *(self.get(ask, "OPENMETEO", "https://api.open-meteo.com/v1/forecast", ttl=3600, params={"latitude": la, "longitude": lo, **want}) for _, la, lo in places))
        rows = []
        for (name, _, _), answer in zip(places, answers):
            if answer:
                d = {k: [v for v in answer["daily"][k] if v is not None] for k in want["daily"].split(",")}
                mean = d["temperature_2m_mean"]
                rows.append({"name": name, "high": max(d["temperature_2m_max"]), "low": min(d["temperature_2m_min"]), "rain": sum(d["precipitation_sum"]), "trend": mean,
                             "heat": sum(max(0.0, 18.3 - t) for t in mean), "cool": sum(max(0.0, t - 18.3) for t in mean)})
        more = [col("rain", "Rain, mm", "number", 0)] if mode == "crops" else [col("heat", "Heating demand (degree days)", "number", 0), col("cool", "Cooling demand (degree days)", "number", 0)]
        return [table([col("name", "Place"), col("high", "Highest °C", "number", 0), col("low", "Lowest °C", "number", 0), *more, col("trend", "14 days", "spark")], rows)], ["14-day forecast by Open-Meteo (open-meteo.com)."]

    # --- Companies ---

    async def show_des(self, ask: Ask) -> Any:
        symbol = ask.symbol or ""
        [quote, record] = await self.each(ask, self.find(ask), self.companies.record(symbol))
        indian = bool(quote and quote.get("currency") == "INR")
        if indian:  # An Indian share can have the same ticker as another US company.
            ask.problems = [p for p in ask.problems if "SEC list" not in p]
            record = None
        name = (record or {}).get("name") or (quote or {}).get("name") or ""
        if not record and (listed := (await self._listed(ask)).get(symbol)):
            name = listed
            ask.problems = [p for p in ask.problems if "SEC list" not in p]
        if not name:
            raise SourceError(f"{symbol} was not found.")
        ask.used |= {"WIKIPEDIA"}
        [about] = await self.each(ask, self.companies.summary(re.sub(r",?\s+(inc|corp|corporation|co|ltd|limited|plc)\.?$", "", name, flags=re.IGNORECASE)))
        sections = []
        if quote:
            sections.append(cards([("Last", quote["last"], "price", quote["src"] + (" · Tracking price" if quote["tracking"] else "")), ("Change", quote["chg"], "pct", "")], title=name))
        if about:
            sections.append({"type": "text", "title": f"Wikipedia: {about['title']}", "text": about["text"], "url": about["url"]})
        if record:
            office = (record.get("addresses") or {}).get("business") or {}
            year_end = str(record.get("fiscalYearEnd") or "")
            facts = [("SEC name", record.get("name")), ("Tickers", ", ".join(record.get("tickers") or [])), ("Exchange", ", ".join(e for e in record.get("exchanges") or [] if e)), ("Industry", record.get("sicDescription")),
                     ("Head office", ", ".join(x for x in (office.get("city"), office.get("stateOrCountryDescription")) if x)), ("Incorporated in", record.get("stateOfIncorporationDescription")),
                     ("Financial year ends", f"{year_end[:2]}/{year_end[2:]} (month/day)" if len(year_end) == 4 else ""), ("Former names", "; ".join(f["name"] for f in (record.get("formerNames") or [])[:3]))]
            sections.append(table([col("k", "Fact"), col("v", "Value")], [{"k": k, "v": v} for k, v in facts if v], title="From SEC EDGAR"))
            forms = self.companies.filings(record)
            latest = [f for form in ("10-K", "20-F", "10-Q", "8-K") if (f := next((x for x in forms if x["form"] == form), None))]
            sections.append(table([col("form", "Form"), col("date", "Filed"), col("title", "Document", "link")], latest, title="Newest reports"))
        return sections, ["The Wikipedia article is matched by name, so check that it is the right company. Text from Wikipedia is CC BY-SA.",
                          "The Stock Intelligence page has the full research view with the Jury."]

    async def show_cf(self, ask: Ask) -> Any:
        symbol = ask.symbol or ""
        if symbol in await self._listed(ask):
            try:
                record = await self.companies.record(symbol)
            except SourceError:
                record = None
            # A few tickers exist in both countries, so the reader can choose.
            if record is None or ask.choose("country", {"in": "India (NSE)", "us": "US (SEC)"}, label="Company") == "in":
                return await self._indian_events(ask, symbol)
        record = await self.companies.record(symbol)
        groups = {"all": "All", "10-K": "Yearly (10-K)", "10-Q": "Quarterly (10-Q)", "8-K": "Events (8-K)", "4": "Insider trades (4)", "13": "Large holders (13D/G)", "S-1": "New shares (S-1)", "DEF 14A": "Shareholder meeting", "20-F": "Foreign yearly (20-F)"}
        form = ask.choose("form", groups)
        rows = [f for f in self.companies.filings(record) if form == "all" or f["form"].split("/")[0] == form or (form == "13" and re.match(r"(SC|SCHEDULE) 13[DG]", f["form"]))]
        return [table([col("date", "Filed"), col("form", "Form"), col("title", "What", "link"), col("period", "Period")], rows, title=record["name"], limit=200)], ["Source: SEC EDGAR."]

    async def _gdelt(self, ask: Ask, query: str) -> list[Row]:
        j = await self.get(ask, "GDELT", "https://api.gdeltproject.org/api/v2/doc/doc", ttl=600,
                           params={"query": f"{query} sourcelang:english", "mode": "artlist", "format": "json", "maxrecords": 30, "sort": "datedesc", "timespan": "2d"})
        out = []
        for a in j.get("articles") or []:
            try:
                at = datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
            except (KeyError, ValueError):
                continue
            out.append({"title": read.plain(a.get("title")), "url": read.web_url(a.get("url")), "at": at, "src": read.plain(a.get("domain"), 60)})
        return out

    async def _hacker_news(self, ask: Ask, query: str, days: int) -> list[Row]:
        since = int(ask.now.timestamp()) // 600 * 600 - days * 86400
        j = await self.get(ask, "HN", "https://hn.algolia.com/api/v1/search", ttl=600, params={"tags": "story", "query": query, "numericFilters": f"created_at_i>{since}", "hitsPerPage": 20})
        return [{"title": read.plain(h["title"]), "url": read.web_url(h.get("url")) or f"https://news.ycombinator.com/item?id={int(h['objectID'])}", "at": h["created_at_i"], "src": "Hacker News"} for h in j["hits"] if h.get("title")]

    @staticmethod
    def _news(rows: list[Row], limit: int = 80) -> dict[str, Any]:
        unique = {r["title"].lower(): r for r in rows if r["url"] and r["title"]}
        return table([col("at", "When", "ago"), col("title", "Headline", "link"), col("src", "Source")], list(unique.values()), sort="-at", limit=limit, empty="No stories loaded.")

    async def show_cn(self, ask: Ask) -> Any:
        symbol = ask.symbol or ""
        listed = await self._listed(ask)
        indian = symbol in listed
        name, record = listed.get(symbol, ""), None
        if not indian:
            quote, record = await asyncio.gather(self.find(ask), self.companies.record(symbol), return_exceptions=True)
            quote = None if isinstance(quote, BaseException) else quote
            record = None if isinstance(record, BaseException) else record
            name = (record or {}).get("name") or (quote or {}).get("name") or ""
        if not name:
            raise SourceError(f"{symbol} was not found. Use its stock symbol, such as RELIANCE or AAPL.")
        name = india.short_name(re.sub(r"[^\w\s&.-]", "", name))
        events = [{"title": f"8-K: {f['title']}", "url": f["url"], "at": read.day_seconds(f["date"]), "src": "SEC filing"} for f in self.companies.filings(record) if f["form"] == "8-K"][:15] if record else []
        official, search, world, stories = await self.each(
            ask, self._nse(ask, "Online_announcements") if indian else asyncio.sleep(0, []), self._google_news(ask, f'"{name}" when:14d', indian), self._gdelt(ask, f'"{name}"'),
            asyncio.sleep(0, []) if indian else self._hacker_news(ask, name, 14))
        events += [e for e in official or [] if india.same_company(e, symbol, name)]
        rows = [{"tag": "", **r} for r in [*events, *(search or []), *(world or []), *(stories or [])]]
        return [self._news(rows, 80)], [f"Searched for “{name}”. Headlines are matched by name and can include other companies.", *(["NSE announcements cover about the last day. Older ones are on the NSE site."] if indian else [])]

    async def show_si(self, ask: Ask) -> Any:
        text, day = None, ask.now.date()
        for back in range(7):
            day = ask.now.date() - timedelta(days=back)
            if day.weekday() < 5:
                try:
                    text = await self.get(ask, "FINRA", f"https://cdn.finra.org/equity/regsho/daily/CNMSshvol{day:%Y%m%d}.txt", ttl=3600, text=True)
                    break
                except SourceError as exc:
                    if "HTTP 40" not in str(exc):
                        raise
        if text is None:
            raise SourceError("FINRA has no short volume file for the last week.")
        rows = read.read_finra(text)
        mine = rows.get((ask.symbol or "").replace("-", "."))
        top = [{"sym": s, "go": f"{s} SI", "ratio": short / total * 100, "total": total} for s, (short, total) in rows.items() if total > 2e6]
        head = cards([("Sold short", mine[0] / mine[1] * 100, "percent", str(day)), ("Short volume", mine[0], "big", "shares"), ("All volume", mine[1], "big", "shares, in this file")] if mine else [], title=ask.symbol or "")
        if not mine:
            ask.problems.append(f"{ask.symbol} is not in the FINRA file. It covers US stocks only.")
        return [head, table([col("sym", "Symbol", "go"), col("ratio", "Sold short", "percent", 1), col("total", "Volume", "big")], top, title="Highest share sold short that day (over 2M shares)", sort="-ratio", limit=25)], [
            "This is one day's short selling reported to FINRA. It is not the total number of shares sold short, and much of it is ordinary market making."]

    # --- Crypto ---

    async def show_crypto(self, ask: Ask) -> Any:
        mode = ask.choose("tab", {"all": "Overview", "top": "Top 100", "funding": "Funding", "venues": "Across exchanges", "defi": "DeFi"})
        if mode == "all":
            async def height() -> int:
                return int(await self.get(ask, "MEMPOOL", "https://mempool.space/api/blocks/tip/height", ttl=60, text=True))

            world, fear, fees, block = await self.each(
                ask, self.get(ask, "COINGECKO", "https://api.coingecko.com/api/v3/global", ttl=300), self.get(ask, "ALTERNATIVE", "https://api.alternative.me/fng/", ttl=3600, params={"limit": 30}),
                self.get(ask, "MEMPOOL", "https://mempool.space/api/v1/fees/recommended", ttl=60), height())
            g = (world or {}).get("data")
            mood = (fear or {}).get("data") or []
            return [cards([
                ("All coins", g["total_market_cap"]["usd"], "money", f"{g['market_cap_change_percentage_24h_usd']:+.2f}% in 24h") if g else None, ("24h volume", g["total_volume"]["usd"], "money", "") if g else None,
                ("Bitcoin share", g["market_cap_percentage"]["btc"], "percent", "") if g else None, ("Ethereum share", g["market_cap_percentage"]["eth"], "percent", "") if g else None,
                ("Fear and Greed", number(mood[0]["value"]), "big", mood[0]["value_classification"]) if mood else None, ("Bitcoin fee, fast", number(fees["fastestFee"]), "big", "sat per vB") if fees else None, ("Bitcoin block", block, "count", "")]),
                lines([("Fear and Greed", sorted([float(m["timestamp"]), float(m["value"])] for m in mood))], title="Fear (0) and greed (100), 30 days", digits=0)], ["Data by CoinGecko, alternative.me and mempool.space."]
        if mode == "top":
            coins = await self.get(ask, "COINGECKO", "https://api.coingecko.com/api/v3/coins/markets", ttl=300, params={"vs_currency": "usd", "order": "market_cap_desc", "per_page": 100, "page": 1, "price_change_percentage": "24h,7d"})
            rows = [{"rank": c["market_cap_rank"], "sym": c["symbol"].upper(), "go": f"{c['symbol'].upper()} GP", "name": c["name"], "last": number(c["current_price"]), "day": number(c.get("price_change_percentage_24h_in_currency")),
                     "week": number(c.get("price_change_percentage_7d_in_currency")), "cap": number(c["market_cap"]), "vol": number(c["total_volume"])} for c in coins]
            return [table([col("rank", "#", "count"), col("sym", "Coin", "go"), col("name", "Name"), col("last", "Price $", "price"), col("day", "24h", "pct"), col("week", "7 days", "pct"), col("cap", "Market value", "money"), col("vol", "24h volume", "money")], rows)], ["Data by CoinGecko."]
        if mode == "defi":
            chains, coins, dex = await self.each(ask, self.get(ask, "DEFILLAMA", "https://api.llama.fi/v2/chains", ttl=600), self.get(ask, "DEFILLAMA", "https://stablecoins.llama.fi/stablecoins", ttl=600, params={"includePrices": "false"}),
                                                 self.get(ask, "DEFILLAMA", "https://api.llama.fi/overview/dexs", ttl=600, params={"excludeTotalDataChart": "true", "excludeTotalDataChartBreakdown": "true"}))
            stable = [{"sym": c["symbol"], "cap": now, "week": pct(now, number((c.get("circulatingPrevWeek") or {}).get("peggedUSD")))} for c in (coins or {}).get("peggedAssets") or []
                      if c.get("pegType") == "peggedUSD" and (now := number((c.get("circulating") or {}).get("peggedUSD")))]
            total = sum(number(c.get("tvl")) or 0 for c in chains or [])
            return [cards([("Locked in DeFi", total or None, "money", "all chains"), ("DEX volume, 24h", number(dex.get("total24h")), "money", "") if dex else None, ("Dollar stablecoins", sum(s["cap"] for s in stable) or None, "money", "")]),
                    table([col("name", "Chain"), col("tvl", "Locked value", "money")], [{"name": c["name"], "tvl": number(c["tvl"])} for c in chains or []], sort="-tvl", limit=20, title="By chain"),
                    table([col("sym", "Coin"), col("cap", "Supply", "money"), col("week", "7 days", "pct")], stable, sort="-cap", limit=15, title="Largest dollar stablecoins")], ["Data by DefiLlama."]

        async def bybit() -> dict[str, Row]:
            j = await self.get(ask, "BYBIT", "https://api.bybit.com/v5/market/tickers", ttl=30, params={"category": "linear"})
            return {r["symbol"][:-4]: {"last": number(r["lastPrice"]), "oi": number(r.get("openInterestValue")), "rate": rate / (number(r.get("fundingIntervalHour")) or 8) if (rate := number(r.get("fundingRate"))) is not None else None}
                    for r in j["result"]["list"] if r["symbol"].endswith("USDT")}

        hyper, other = await self.each(ask, self.markets._hyperliquid(is_owner=ask.is_owner), bybit())
        main = {r["sym"]: r for r in hyper or []}
        other = other or {}
        if mode == "funding":
            rows = [{"sym": s, "go": f"{s} GP", "last": (main.get(s) or other.get(s))["last"], "a": a * 100 if (a := main.get(s, {}).get("funding")) is not None else None, "b": b * 100 if (b := other.get(s, {}).get("rate")) is not None else None,
                     "oi": main.get(s, {}).get("oi"), "oi_b": other.get(s, {}).get("oi")} for s in main.keys() | other.keys() if (main.get(s, {}).get("vol") or 0) > 1e6 or (other.get(s, {}).get("oi") or 0) > 1e7]
            return [table([col("sym", "Coin", "go"), col("last", "Price $", "price"), col("a", "Hyperliquid, per hour", "pct4"), col("b", "Bybit, per hour", "pct4"), col("oi", "Hyperliquid open interest", "money"), col("oi_b", "Bybit open interest", "money")], rows, sort="-oi", limit=80)], [
                "When funding is positive, traders betting on a rise pay those betting on a fall. Bybit's rate is divided by its own payment interval."]
        coins = {"BTC": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD", "XRP": "XRPUSD"}

        async def coinbase(coin: str) -> float | None:
            return number((await self.get(ask, "COINBASE", f"https://api.exchange.coinbase.com/products/{coin}-USD/ticker", ttl=15))["price"])

        async def kraken(pair: str) -> float | None:
            j = await self.get(ask, "KRAKEN", "https://api.kraken.com/0/public/Ticker", ttl=15, params={"pair": pair})
            return number(next(iter(j["result"].values()))["c"][0])

        spot, *singles = await self.each(ask, self.markets._binance(is_owner=ask.is_owner), *(coinbase(c) for c in coins), *(kraken(p) for p in coins.values()))
        binance = {r["sym"]: r["last"] for r in spot or []}
        rows = []
        for i, coin in enumerate(coins):
            prices = {"binance": binance.get(coin), "coinbase": singles[i], "kraken": singles[i + len(coins)], "bybit": other.get(coin, {}).get("last"), "hyper": main.get(coin, {}).get("last")}
            known = [p for p in prices.values() if p]
            rows.append({"sym": coin, "go": f"{coin} GP", **prices, "gap": (max(known) / min(known) - 1) * 100 if len(known) > 1 else None})
        return [table([col("sym", "Coin", "go"), *[col(k, n, "price") for k, n in (("binance", "Binance"), ("coinbase", "Coinbase"), ("kraken", "Kraken"), ("bybit", "Bybit future"), ("hyper", "Hyperliquid future"))], col("gap", "Biggest gap", "percent", 3)], rows)], [
            "Binance and the futures are priced in USDT or USDC, the others in dollars. Fees usually cost more than the gap."]

    async def show_omon(self, ask: Ask) -> Any:
        coins = ("BTC", "ETH", "SOL", "XRP")
        coin = ask.choose("coin", {c: c for c in coins}, ask.symbol if ask.symbol in coins else "BTC", "Coin")
        ask.symbol, currency = coin, coin if coin in ("BTC", "ETH") else "USDC"
        end = int(ask.now.timestamp()) // 600 * 600_000
        parts = [self.get(ask, "DERIBIT", "https://www.deribit.com/api/v2/public/get_book_summary_by_currency", ttl=30, params={"currency": currency, "kind": "option"})]
        if currency != "USDC":
            parts.append(self.get(ask, "DERIBIT", "https://www.deribit.com/api/v2/public/get_volatility_index_data", ttl=600, params={"currency": coin, "start_timestamp": end - 30 * 86_400_000, "end_timestamp": end, "resolution": 43200}))
        book, *more = await self.each(ask, *parts)
        now = ask.now.timestamp()
        found = [(r, o) for r in (book or {}).get("result") or [] if (o := read.read_option(r["instrument_name"])) and o["base"] == coin and o["ends"] > now]
        if not found:
            raise SourceError(ask.problems.pop() if ask.problems else f"Deribit lists no open {coin} options now.")
        dates = {o["label"]: o["label"] for _, o in sorted(found, key=lambda x: x[1]["ends"])}
        picked = ask.choose("exp", dict(list(dates.items())[:16]), list(dates)[min(2, len(dates) - 1)], "Ends")
        chosen = [(r, o) for r, o in found if o["label"] == picked]
        forward = number(chosen[0][0].get("underlying_price")) or 0.0
        years = (chosen[0][1]["ends"] - now) / (365 * 86400)
        rows: dict[float, Row] = {}
        for r, o in chosen:
            if not forward * 0.6 < o["strike"] < forward * 1.5:
                continue
            side, row = ("c" if o["call"] else "p"), rows.setdefault(o["strike"], {"strike": o["strike"]})
            scale = 1.0 if currency == "USDC" else forward  # BTC and ETH options are priced in the coin.
            iv = number(r.get("mark_iv"))
            greeks = math_.black_scholes(forward, o["strike"], years, 0.0, iv / 100, o["call"]) if iv else None
            row |= {f"{side}bid": b * scale if (b := number(r.get("bid_price"))) else None, f"{side}ask": a * scale if (a := number(r.get("ask_price"))) else None, f"{side}iv": iv or None, f"{side}oi": number(r.get("open_interest")), f"{side}delta": greeks["delta"] if greeks else None}
        ordered = [rows[k] for k in sorted(rows)]
        middle = min(ordered, key=lambda r: abs(r["strike"] - forward), default={})
        index = [[p[0] / 1000, p[4]] for p in (((more[0] or {}).get("result") or {}).get("data") or [])] if more else []
        side = lambda s, n: [col(f"{s}oi", f"{n} open", "number", 1), col(f"{s}delta", "Delta", "number"), col(f"{s}iv", "IV", "percent", 1), col(f"{s}bid", "Bid $", "price"), col(f"{s}ask", "Ask $", "price")]  # noqa: E731
        return [cards([(f"{coin} price for {picked}", forward, "price", f"{years * 365:.1f} days left"), ("Expected movement (IV)", middle.get("civ") or middle.get("piv"), "percent", "a year, at today's price"), ("Volatility index (DVOL)", index[-1][1] if index else None, "number", "")]),
                lines([("Calls", [[r["strike"], r["civ"]] for r in ordered if r.get("civ")]), ("Puts", [[r["strike"], r["piv"]] for r in ordered if r.get("piv")])], title="Implied volatility by strike price", x="number", unit="%", digits=1),
                table([*side("c", "Calls"), col("strike", "Strike $", "price"), *side("p", "Puts")], ordered), lines([("DVOL", index)], title="Volatility index, 30 days", digits=1)], [
            "From Deribit. Delta is our own Black-Scholes calculation. Free stock option prices do not exist, so this covers coins only."]

    # --- News and tools ---

    async def show_n(self, ask: Ask) -> Any:
        mode = ask.choose("tab", {"india": "India", "world": "World markets", "banks": "Central banks", "tech": "Technology", "rules": "US rules"})
        if mode == "india":
            async def feed(code: str, url: str) -> list[Row]:
                return read.read_feed(await self.get(ask, code, url, ttl=600, text=True), SOURCES[code].name, 30)

            parts = await self.each(
                ask, feed("MINT", "https://www.livemint.com/rss/markets"), feed("BUSINESSLINE", "https://www.thehindubusinessline.com/markets/feeder/default.rss"), feed("SEBI", "https://www.sebi.gov.in/sebirss.xml"),
                self._google_news(ask, "(sensex OR nifty OR RBI) stocks when:2d", True), self._gdelt(ask, '(sensex OR nifty OR "reserve bank of india" OR "indian stocks")'))
            return [self._news([r for p in parts for r in p or []], 120)], ["Headlines link to each publisher. For one company, type its symbol and CN, such as TCS CN. For official announcements, type RADAR."]
        if mode == "world":
            query = '(economy OR inflation OR "central bank" OR "stock market")'
            return [self._news(await self._gdelt(ask, query))], ["Headlines found by GDELT. Some networks cannot reach it."]
        if mode == "tech":
            parts = await self.each(ask, *(self._hacker_news(ask, q, 3) for q in ("stock market", "federal reserve", "inflation", "earnings", "ipo", "tariffs")))
            return [self._news([r for p in parts for r in p or []])], []
        if mode == "rules":
            j = await self.get(ask, "FEDREG", "https://www.federalregister.gov/api/v1/documents.json", ttl=1800, params={"per_page": 25, "order": "newest", "conditions[significant]": 1})
            return [self._news([{"title": read.plain(d["title"]), "url": read.web_url(d["html_url"]), "at": read.day_seconds(d["publication_date"]), "src": "Federal Register"} for d in j["results"]])], []
        feeds = [("RBI", "https://www.rbi.org.in/pressreleases_rss.xml"), ("FED", "https://www.federalreserve.gov/feeds/press_all.xml"), ("ECB", "https://www.ecb.europa.eu/rss/press.html"), ("BOE", "https://www.bankofengland.co.uk/rss/news"),
                 ("BOJ", "https://www.boj.or.jp/en/rss/whatsnew.xml"), ("CFTC", "https://www.cftc.gov/RSS/RSSGP/rssgp.xml"), ("BIS", "https://www.bis.org/doclist/all_pressrels.rss")]
        parts = await self.each(ask, *(self.get(ask, code, url, ttl=900, text=True) for code, url in feeds))
        return [self._news([r for (code, _), text in zip(feeds, parts) if text for r in read.read_feed(text, SOURCES[code].name)])], []

    async def show_alrt(self, ask: Ask) -> Any:
        return [{"type": "alerts"}], ["Prices are checked about once a minute while the app is running. Alerts show only inside the app."]

    async def show_hours(self, ask: Ask) -> Any:
        countries = sorted({e.country for e in math_.EXCHANGES})
        answers = await self.each(ask, *(self.get(ask, "NAGER", f"https://date.nager.at/api/v3/PublicHolidays/{ask.now.year}/{c}", ttl=86400) for c in countries if c not in ("IN", "AE", "SA", "TW", "MY", "TH")))
        holidays: dict[str, set[date]] = {}
        for answer in answers:
            for h in answer or []:
                if h.get("global") and "Public" in (h.get("types") or []):
                    holidays.setdefault(h["countryCode"], set()).add(date.fromisoformat(h["date"]))
        rows = [{"code": e.code, "name": e.name, "hours": f"{e.opens}–{e.closes}" + (f" (lunch {e.lunch[0]}–{e.lunch[1]})" if e.lunch else ""), **math_.session(e, ask.now, holidays.get(e.country, set()))} for e in math_.EXCHANGES]
        for r in rows:
            m = r["minutes"]
            r["next"] = "" if m is None else ({"open": "closes", "lunch": "reopens"}.get(r["state"], "opens") + " in " + (f"{m // 1440}d {m % 1440 // 60}h" if m >= 1440 else f"{m // 60}h {m % 60}m"))
            if e_lunch := next(e.lunch for e in math_.EXCHANGES if e.code == r["code"]):
                if r["state"] == "open" and r["local"] < e_lunch[0]:
                    r["next"] = r["next"].replace("closes", "lunch")
        columns = [col("code", "Exchange"), col("name", "Name"), col("state", "Now", "state"), col("next", "Next"), col("local", "Local time"), col("hours", "Hours (local)")]
        return [table(columns, rows)], ["Normal hours. Public holidays come from Nager.Date; exchanges can also close on other days.",
                                        "There is no free holiday list for India, the UAE, Saudi Arabia, Taiwan, Malaysia and Thailand, so their holidays are not marked."]

    async def show_src(self, ask: Ask) -> Any:
        rows = []
        for code, s in SOURCES.items():
            status = self.client.status[code]
            state, text = status["state"], status["error"]
            try:
                self.client.check(code, is_owner=ask.is_owner)
            except SourceError as exc:
                state, text = "OFF", str(exc)
            rows.append({"code": code, "title": s.name, "url": s.home, "what": s.provides, "state": state.lower(), "at": status["at"], "text": text})
        rows.sort(key=lambda r: ("error", "off", "ok", "unused").index(r["state"]))
        columns = [col("title", "Source", "link"), col("what", "Gives"), col("state", "Status", "state"), col("at", "Last used", "ago"), col("text", "Message", "wrap")]
        missing = ",".join(c for c, s in SOURCES.items() if s.needs_acceptance and c not in self.client.accepted)
        notes = ["Your server contacts these sites. Your browser never does."]
        if ask.is_owner and missing:
            notes.append(f"Sources that are off for now: {missing}. Read the terms of each one you want, then list only those in GLOBAL_SOURCES_ACCEPTED in .env.")
        return [table(columns, rows)], notes

    async def show_help(self, ask: Ask) -> Any:
        rows = [{"code": code, "go": f"{FIRST_SYMBOL[code]} {code}" if symbol else code, "title": title, "group": group, "example": f"{FIRST_SYMBOL[code]} {code}" if symbol else code} for code, (title, group, symbol) in FUNCTIONS.items()]
        kinds = ", ".join(f"{k}: {' '.join(v.split()[:5])}" for k, v in KINDS.items() if k != "preipo")
        return [table([col("code", "Command", "go"), col("title", "What it shows"), col("group", "Group"), col("example", "Example")], rows)], [
            "Type a command in the box and press Enter. Press / to jump to the box. A symbol alone opens its chart.",
            f"Symbols you can use, when their source is on. {kinds}. Coins: {' '.join(COINS[:5])}. Currencies: USDINR, EURUSD. Stocks: RELIANCE, TCS, AAPL.",
            "Every table has a CSV button. The file opens in Excel or Google Sheets.",
        ]

