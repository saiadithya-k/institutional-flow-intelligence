"""One list of every market the terminal can show, whichever source it comes from.

Hyperliquid and Kraken xStocks prices only follow the real asset. They are marked as tracking
prices, and nothing here is stored or passed to the flow detectors.
"""

import asyncio
from collections.abc import Callable
from datetime import datetime, timezone
import re
import time
from typing import Any
from uuid import UUID

from app.core.exceptions import IFIException
from app.global_terminal.analytics import number, pct
from app.global_terminal.sources import SourceClient, SourceError

HYPERLIQUID = "https://api.hyperliquid.xyz/info"
KRAKEN = "https://api.kraken.com/0/public/"
BINANCE = "https://data-api.binance.vision/api/v3/"
FRANKFURTER = "https://api.frankfurter.dev/v1/"

KINDS = {
    "index": "SP500 XYZ100 JP225 KR200 NIFTY IBOV DXY VIX VOL",
    "fx": "EUR JPY GBP KRW",
    "commodity": "GOLD SILVER CL BRENTOIL NATGAS COPPER URANIUM ALUMINIUM PLATINUM PALLADIUM CORN WHEAT TTF HO",
    "etf": "MAGS BOT H100 EWY EWJ EWZ EWT XLE SMH TLT URNM KRE XBI SOXL SOXS TQQQ KORU MUU SNXX",
    "preipo": "OPENAI DEEPSEEK MINIMAX ZHIPU UNITREE SHEIN CXMT YMTC KSTR NCLD",
}
KIND_OF = {s: kind for kind, symbols in KINDS.items() for s in symbols.split()}
NAMES = {
    "SP500": "S&P 500", "XYZ100": "Nasdaq-100", "JP225": "Nikkei 225", "KR200": "KOSPI 200", "NIFTY": "Nifty 50",
    "IBOV": "Bovespa", "DXY": "US Dollar Index", "VIX": "VIX volatility", "GOLD": "Gold", "SILVER": "Silver",
    "CL": "WTI crude oil", "BRENTOIL": "Brent crude oil", "NATGAS": "Natural gas", "COPPER": "Copper",
    "URANIUM": "Uranium", "ALUMINIUM": "Aluminium", "PLATINUM": "Platinum", "PALLADIUM": "Palladium",
    "CORN": "Corn", "WHEAT": "Wheat", "TTF": "EU natural gas (TTF)", "HO": "Heating oil", "EUR": "EUR/USD",
    "JPY": "USD/JPY", "GBP": "GBP/USD", "KRW": "USD/KRW", "RELIANCE": "Reliance Industries", "JIO": "Jio Platforms",
}
FX_PAIRS = ("EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "EURGBP", "EURJPY", "EURCHF")
COINS = ("BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "AVAX", "LINK", "DOT", "LTC", "TRX", "SUI", "NEAR")
FX_CODES = set(
    "AUD BRL CAD CHF CNY CZK DKK EUR GBP HKD HUF IDR ILS INR ISK JPY KRW MXN MYR NOK NZD PHP PLN RON SEK SGD THB TRY USD ZAR".split()
)
ALIASES = {"NIFTY50": "NIFTY", "SPX": "SP500", "NDX": "XYZ100", "NASDAQ100": "XYZ100", "OIL": "CL", "WTI": "CL", "BRENT": "BRENTOIL", "XAUUSD": "GOLD"}
INTERVALS = {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}
SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9.\-_&/]{0,23}")

Row = dict[str, Any]


def clean_symbol(text: str) -> str:
    symbol = text.strip().upper()
    if not SYMBOL.fullmatch(symbol):
        raise SourceError("That is not a valid symbol.")
    return symbol


def _kraken_pair(key: str) -> str:
    """XXBTZUSD and ZEURZUSD carry an extra letter in front of each currency."""
    return key[1:4] + key[5:] if len(key) == 8 and key[0] in "XZ" and key[4] in "XZ" else key


class Markets:
    def __init__(self, *, client: SourceClient, own_quotes: Any, watched: Callable[[UUID], list[str]] | None = None) -> None:
        self.client = client
        self.own = own_quotes
        self.watched = watched or (lambda _: [])

    async def _hyperliquid(self, *, is_owner: bool, dex: str = "") -> list[Row]:
        ask = {"type": "metaAndAssetCtxs", **({"dex": dex} if dex else {})}
        (meta, context), old = await self.client.fetch("HYPERLIQUID", HYPERLIQUID, is_owner=is_owner, ttl=10, post=ask)
        rows = []
        for asset, now in zip(meta["universe"], context):
            last = number(now.get("markPx"))
            if asset.get("isDelisted") or not last:
                continue
            symbol = asset["name"].split(":")[-1]
            interest = number(now.get("openInterest"))
            rows.append(
                {
                    "sym": symbol, "name": NAMES.get(symbol, symbol), "kind": KIND_OF.get(symbol, "stock") if dex else "crypto",
                    "src": "Hyperliquid", "id": asset["name"], "last": last, "chg": pct(last, number(now.get("prevDayPx"))),
                    "vol": number(now.get("dayNtlVlm")), "oi": interest * last if interest is not None else None,
                    "funding": number(now.get("funding")), "tracking": bool(dex), "old": old,
                }
            )
        return rows

    async def _kraken(self, *, is_owner: bool, stocks: bool) -> list[Row]:
        params = {"asset_class": "tokenized_asset"} if stocks else {"pair": ",".join(FX_PAIRS)}
        answer, old = await self.client.fetch("KRAKEN", KRAKEN + "Ticker", is_owner=is_owner, ttl=15, params=params)
        rows = []
        for key, t in (answer.get("result") or {}).items():
            last, opened = number(t["c"][0]), number(t["o"])
            if not last:
                continue
            if stocks:
                found = re.fullmatch(r"([A-Z.]+)xUSD", key)
                if not found:
                    continue
                symbol, name, kind = found[1], NAMES.get(found[1], found[1]), "stock"
                volume = (number(t["v"][1]) or 0) * (number(t["p"][1]) or 0)
            else:
                symbol = _kraken_pair(key)
                name, kind, volume = f"{symbol[:3]}/{symbol[3:]}", "fx", None
            rows.append(
                {
                    "sym": symbol, "name": name, "kind": kind, "src": "Kraken", "id": key, "last": last, "chg": pct(last, opened),
                    "vol": volume, "bid": number(t["b"][0]), "ask": number(t["a"][0]), "tracking": stocks, "old": old,
                }
            )
        return rows

    async def _binance(self, *, is_owner: bool) -> list[Row]:
        symbols = "[" + ",".join(f'"{c}USDT"' for c in COINS) + "]"
        answer, old = await self.client.fetch(
            "BINANCE", BINANCE + "ticker/24hr", is_owner=is_owner, ttl=15, params={"symbols": symbols}
        )
        return [
            {
                "sym": t["symbol"].removesuffix("USDT"), "name": t["symbol"].removesuffix("USDT"), "kind": "crypto", "src": "Binance",
                "id": t["symbol"], "last": number(t["lastPrice"]), "chg": number(t["priceChangePercent"]),
                "vol": number(t["quoteVolume"]), "tracking": False, "old": old,
            }
            for t in answer
        ]

    async def _own_prices(self, *, is_owner: bool, user_id: UUID | None) -> list[Row]:
        """Prices from the owner's own Upstox and Alpaca keys."""
        if not is_owner or self.own is None:
            return []
        result = await self.own.latest(watched=self.watched(user_id) if user_id else [])
        rows = []
        for q in result.items:
            symbol = q.symbol.replace(" ", "")
            rows.append(
                {
                    "sym": "NIFTY" if symbol == "NIFTY50" else symbol, "name": q.name, "kind": "stock" if q.kind == "STOCK" else "index",
                    "src": "Upstox" if q.source == "UPSTOX" else "Alpaca (IEX)", "id": q.symbol, "exchange": q.exchange, "currency": q.currency,
                    "last": q.price, "chg": q.change_pct, "vol": None, "tracking": False, "old": False,
                    "note": "fund that follows the index" if q.kind == "INDEX_FUND" else "",
                }
            )
        return rows

    async def universe(self, *, is_owner: bool, user_id: UUID | None) -> tuple[list[Row], list[str]]:
        """Every market, real exchange prices first, and why any source is missing."""
        groups = await asyncio.gather(
            self._own_prices(is_owner=is_owner, user_id=user_id),
            self._hyperliquid(is_owner=is_owner, dex="xyz"),
            self._binance(is_owner=is_owner),
            self._hyperliquid(is_owner=is_owner),
            self._kraken(is_owner=is_owner, stocks=False),
            self._kraken(is_owner=is_owner, stocks=True),
            return_exceptions=True,
        )
        rows: list[Row] = []
        seen: dict[str, Row] = {}
        problems: list[str] = []
        for group in groups:
            if isinstance(group, (SourceError, IFIException)):
                problems.append(str(group))
            elif isinstance(group, (KeyError, TypeError, ValueError, IndexError, AttributeError)):
                problems.append("A price source sent an answer in a new format.")
            elif isinstance(group, BaseException):
                raise group
            else:
                for row in group:
                    first = seen.get(row["sym"])
                    if first is None and row["last"]:
                        seen[row["sym"]] = row
                        rows.append(row)
                    elif first and first["kind"] == row["kind"] == "crypto" and "funding" in row:
                        # The price stays the exchange's; only the future has funding and open interest.
                        first |= {"funding": row["funding"], "oi": row["oi"]}
        return rows, list(dict.fromkeys(problems))

    async def resolve(self, text: str, *, is_owner: bool, user_id: UUID | None) -> Row:
        symbol = clean_symbol(text)
        plain = ALIASES.get(symbol, symbol.replace("/", ""))
        rows, problems = await self.universe(is_owner=is_owner, user_id=user_id)
        by_symbol = {r["sym"]: r for r in rows}
        for name in (plain, re.sub(r"(USDT?|-USD)$", "", plain)):
            if name in by_symbol:
                return by_symbol[name]
        base, quote = plain[:3], plain[3:]
        if len(plain) == 6 and base in FX_CODES and quote in FX_CODES and base != quote:
            series = await self.fx_history(base, quote, 30)
            if len(series) > 1:
                return {
                    "sym": plain, "name": f"{base}/{quote}", "kind": "fx", "src": "Frankfurter (ECB, daily)", "id": plain,
                    "last": series[-1][1], "chg": pct(series[-1][1], series[-2][1]), "vol": None, "tracking": False, "old": False,
                }
        why = f" {problems[0]}" if problems else ""
        raise SourceError(f"{symbol} was not found in the sources that are on.{why}")

    async def fx_history(self, base: str, quote: str, days: int) -> list[tuple[float, float]]:
        start = time.strftime("%Y-%m-%d", time.gmtime(time.time() - days * 86400))
        answer, _ = await self.client.fetch(
            "FRANKFURTER", f"{FRANKFURTER}{start}..", is_owner=False, ttl=3600, params={"base": base, "symbols": quote}
        )
        return [
            (day_seconds(day), float(rates[quote])) for day, rates in sorted((answer.get("rates") or {}).items()) if rates.get(quote)
        ]

    async def candles(self, row: Row, interval: str, *, is_owner: bool) -> list[list[float]]:
        """Bars as [time, open, high, low, close, volume], oldest first."""
        seconds, source = INTERVALS[interval], row["src"]
        raw: list[Any] = []
        if source == "Hyperliquid":
            end = int(time.time() // 30) * 30
            ask = {"coin": row["id"], "interval": interval, "startTime": (end - seconds * 400) * 1000, "endTime": end * 1000}
            answer, _ = await self.client.fetch(
                "HYPERLIQUID", HYPERLIQUID, is_owner=is_owner, ttl=30, post={"type": "candleSnapshot", "req": ask}
            )
            raw = [[k["t"] / 1000, k["o"], k["h"], k["l"], k["c"], k["v"]] for k in answer]
        elif source == "Kraken":
            params = {"pair": row["id"], "interval": seconds // 60}
            if row["tracking"]:
                params["asset_class"] = "tokenized_asset"
            answer, _ = await self.client.fetch("KRAKEN", KRAKEN + "OHLC", is_owner=is_owner, ttl=30, params=params)
            series = next((v for k, v in (answer.get("result") or {}).items() if k != "last"), [])
            raw = [[k[0], k[1], k[2], k[3], k[4], k[6]] for k in series]
        elif source == "Binance":
            answer, _ = await self.client.fetch(
                "BINANCE", BINANCE + "klines", is_owner=is_owner, ttl=30,
                params={"symbol": row["id"], "interval": interval, "limit": 500},
            )
            raw = [[k[0] / 1000, k[1], k[2], k[3], k[4], k[5]] for k in answer]
        elif source.startswith(("Upstox", "Alpaca")):
            raw = await self.own.candles(
                symbol=row["id"], exchange=row["exchange"], source="UPSTOX" if source == "Upstox" else "ALPACA", interval=interval
            )
        elif row["kind"] == "fx":
            raw = [[t, v, v, v, v, 0] for t, v in await self.fx_history(row["sym"][:3], row["sym"][3:], 730)]
        bars = [[number(x) or 0.0 for x in bar] for bar in raw]
        return sorted(b for b in bars if b[4] > 0)


def day_seconds(day: str) -> float:
    """Seconds since 1970 of a YYYY-MM-DD date."""
    return datetime.strptime(day[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
