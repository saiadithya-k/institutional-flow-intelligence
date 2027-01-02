"""Latest prices of Indian and US stocks and indices, for the owner's own screen.

Nothing here is stored or published: Upstox prices are price updates, not trades, and both
providers allow personal use only.
"""

import asyncio
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone
import gzip
import json
import logging
from typing import Any, Literal

import httpx
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import DataAccessPolicyService
from app.market_data.instruments.models import Exchange, Instrument

logger = logging.getLogger(__name__)

CACHE_SECONDS = 10.0
CLOSED_CACHE_SECONDS = 60.0
KEEP_LAST_PRICES = timedelta(hours=24)
ERROR_CACHE_SECONDS = 30.0
REQUEST_TIMEOUT_SECONDS = 20.0
LIVE_WITHIN = timedelta(minutes=20)
INSTRUMENT_LIST_MAX_AGE = timedelta(hours=24)
MAX_STOCKS = 200
BATCH = 100
UPSTOX_BATCH = 250  # Upstox takes up to 500 in one request; fewer requests stay far below its limits.
UPSTOX_INSTRUMENT_URL = "https://assets.upstox.com/market-quote/instruments/exchange/{exchange}.json.gz"

INDIA_OFFSET = 19_800  # Seconds that India is ahead of UTC.
INDIAN_INDICES = {
    "NSE_INDEX|Nifty 50": ("NIFTY 50", "NSE"),
    "NSE_INDEX|Nifty Bank": ("BANKNIFTY", "NSE"),
    "BSE_INDEX|SENSEX": ("SENSEX", "BSE"),
    "NSE_INDEX|India VIX": ("INDIA VIX", "NSE"),
}
# The free US feed has no index values, so funds that follow the index stand in and are named as funds.
US_INDEX_FUNDS = {"SPY": "S&P 500 fund", "QQQ": "Nasdaq 100 fund", "DIA": "Dow Jones fund"}


class LiveQuote(BaseModel):
    symbol: str
    name: str
    exchange: str
    kind: Literal["INDEX", "INDEX_FUND", "STOCK"]
    currency: str
    price: float
    change: float | None = None
    change_pct: float | None = None
    as_of: datetime | None = None
    status: Literal["LIVE", "LAST_PRICE"] = "LAST_PRICE"
    source: str


class QuoteSource(BaseModel):
    provider: str
    covers: str
    state: Literal["OK", "OFF", "NEEDS_TERMS", "NO_KEY", "ERROR"]
    message: str = ""


class LiveQuotesResult(BaseModel):
    items: list[LiveQuote]
    sources: list[QuoteSource]
    fetched_at: datetime


def _millis(value: Any) -> datetime | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(number / 1000, tz=timezone.utc) if number > 0 else None


def _pct(price: float, change: float | None) -> float | None:
    if change is None or price - change <= 0:
        return None
    return round(change / (price - change) * 100, 2)


def _by_day(bars: list[list[float]], interval: str, offset: int) -> list[list[float]]:
    """Put a daily bar at 00:00 UTC of its trading day. Upstox starts an Indian day at 18:30 UTC of the day before."""
    if interval not in ("1d", "1w"):
        return bars
    return [[(b[0] + offset) // 86_400 * 86_400, *b[1:]] for b in bars]


def _mark_live(quotes: list[LiveQuote], now: datetime) -> None:
    """An index carries no trade time, so it counts as live while its stocks are trading."""
    newest = max((q.as_of for q in quotes if q.as_of), default=None)
    for q in quotes:
        moment = q.as_of or newest
        if moment is not None and now - moment <= LIVE_WITHIN:
            q.status = "LIVE"


class LiveQuoteService:
    """Reads latest prices on request and keeps them for a few seconds."""

    def __init__(
        self,
        *,
        settings: Settings,
        policy_service: DataAccessPolicyService,
        session_factory: async_sessionmaker[AsyncSession],
        upstox_client: Any,
        alpaca_client: Any,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.policy = policy_service
        self.session_factory = session_factory
        self.upstox = upstox_client
        self.alpaca = alpaca_client
        self._http = http_client
        self._lock = asyncio.Lock()
        self._cache: dict[tuple[str, ...], tuple[datetime, LiveQuotesResult]] = {}
        self._keys: dict[str, tuple[datetime, dict[str, str]]] = {}
        self._last: dict[str, tuple[datetime, list[LiveQuote]]] = {}
        self._charts: dict[tuple[str, ...], tuple[datetime, list[list[float]]]] = {}

    async def latest(
        self, *, watched: Iterable[str] = (), now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    ) -> LiveQuotesResult:
        """Return the newest prices. `watched` adds watchlist stocks, such as `NSE:TCS`."""
        key = tuple(sorted(set(watched)))
        async with self._lock:
            hit = self._cache.get(key)
            if hit and now() < hit[0]:
                return hit[1]
            stocks = await self._stocks(key)
            groups = await asyncio.gather(self._india(stocks), self._us(stocks))
            moment = now()
            items: list[LiveQuote] = []
            for quotes, source in groups:
                if quotes:
                    _mark_live(quotes, moment)
                    self._last[source.provider] = (moment, quotes)
                elif source.state == "ERROR" and (last := self._last.get(source.provider)) and moment - last[0] < KEEP_LAST_PRICES:
                    quotes = [q.model_copy(update={"status": "LAST_PRICE"}) for q in last[1]]
                    source.message = f"{source.message} These are the last prices it sent, {last[0]:%d %b %H:%M} UTC."
                items.extend(quotes)
            result = LiveQuotesResult(items=items, sources=[s for _, s in groups], fetched_at=moment)
            failed = any(s.state == "ERROR" for s in result.sources)
            trading = any(q.status == "LIVE" for q in items)
            keep = ERROR_CACHE_SECONDS if failed else CACHE_SECONDS if trading else CLOSED_CACHE_SECONDS
            self._cache = {key: (moment + timedelta(seconds=keep), result)}
            return result

    async def candles(self, *, symbol: str, exchange: str, source: str, interval: str) -> list[list[float]]:
        """Price bars for a chart: [time, open, high, low, close, volume], oldest first. Not stored."""
        key = (source, exchange, symbol, interval)
        now = datetime.now(timezone.utc)
        hit = self._charts.get(key)
        if hit and now < hit[0]:
            return hit[1]
        upstox = source == "UPSTOX"
        blocked = self._unavailable(
            source, "Charts", enabled=self.settings.UPSTOX_ENABLED if upstox else self.settings.ALPACA_ENABLED,
            has_key=self.upstox.has_token if upstox else self.alpaca.has_credentials,
            scope=DataAccessScope.PERSONAL if upstox else DataAccessScope.TEAM,
        )
        if blocked:
            raise IFIException(status_code=409, error_code="PRICE_SOURCE_OFF", message=blocked.message)
        async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
            bars = await (
                self._upstox_candles(symbol, exchange, interval, now) if upstox else self._alpaca_candles(symbol, interval, now)
            )
        if len(self._charts) >= 200:
            self._charts.clear()
        self._charts[key] = (now + timedelta(seconds=60), bars)
        return bars

    async def _upstox_candles(self, symbol: str, exchange: str, interval: str, now: datetime) -> list[list[float]]:
        # How each bar size is asked for, and how many days Upstox returns in one request.
        unit, size, days = {
            "15m": ("minutes", 15, 28), "1h": ("hours", 1, 85), "4h": ("hours", 4, 85),
            "1d": ("days", 1, 730), "1w": ("weeks", 1, 1825),
        }[interval]
        instrument = next((k for k, v in INDIAN_INDICES.items() if v == (symbol, exchange)), None)
        if instrument is None:
            instrument = (await self._upstox_keys(exchange)).get(symbol)
        if instrument is None:
            raise IFIException(status_code=404, error_code="SYMBOL_NOT_FOUND", message=f"Upstox has no chart for {symbol}.")
        rows = await self.upstox.get_historical_candles_v3(
            instrument_key=instrument, unit=unit, interval=size, to_date=now.date(), from_date=(now - timedelta(days=days)).date()
        )
        if interval != "1w":  # The history stops at the last finished day, so add today.
            rows += await self.upstox.get_intraday_candles_v3(instrument_key=instrument, unit=unit, interval=size)
        bars = {
            r.open_time_utc: [r.open_time_utc.timestamp(), *map(float, (r.open, r.high, r.low, r.close)), float(r.volume)]
            for r in rows
        }
        return _by_day([bars[t] for t in sorted(bars)], interval, INDIA_OFFSET)

    async def _alpaca_candles(self, symbol: str, interval: str, now: datetime) -> list[list[float]]:
        size, days = {"15m": ("15Min", 45), "1h": ("1Hour", 150), "4h": ("4Hour", 365), "1d": ("1Day", 730), "1w": ("1Week", 1825)}[interval]
        answer = await self.alpaca.get_bars(
            symbols=[symbol], timeframe=size, start=(now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            adjustment="split", limit=10_000,
        )
        bars = [
            [datetime.fromisoformat(b["t"]).timestamp(), *(float(b[k]) for k in ("o", "h", "l", "c", "v"))]
            for b in (answer.get("bars") or {}).get(symbol) or []
        ]
        return _by_day(bars, interval, 0)

    async def _stocks(self, watched: tuple[str, ...]) -> dict[str, dict[str, str]]:
        """Stock names by exchange: the watchlist first, then the instrument list."""
        out: dict[str, dict[str, str]] = {e: {} for e in ("NSE", "BSE", "NASDAQ", "NYSE")}
        for item in watched:
            exchange, _, symbol = item.partition(":")
            if exchange in out and symbol:
                out[exchange][symbol] = symbol
        async with self.session_factory() as session:
            rows = await session.execute(
                select(Exchange.exchange_code, Instrument.symbol, Instrument.name)
                .join(Exchange, Instrument.exchange_id == Exchange.id)
                .where(Exchange.exchange_code.in_(list(out)), Instrument.asset_class.in_(("EQUITY", "ETF")))
                .order_by(Instrument.symbol)
                .limit(1000)
            )
            for exchange, symbol, name in rows:
                if symbol in out[exchange] or len(out[exchange]) < MAX_STOCKS:
                    out[exchange][symbol] = name or symbol
        return out

    def _unavailable(self, provider: str, covers: str, *, enabled: bool, has_key: bool, scope: DataAccessScope) -> QuoteSource | None:
        if not enabled:
            return QuoteSource(provider=provider, covers=covers, state="OFF", message=f"Set {provider}_ENABLED=true in .env.")
        if not has_key:
            return QuoteSource(provider=provider, covers=covers, state="NO_KEY", message=f"The {provider} key is missing in .env.")
        decision = self.policy.check_access(provider, DataPurpose.ANALYTICS, scope, record_metrics=False)
        if not decision.allowed:
            return QuoteSource(
                provider=provider, covers=covers, state="NEEDS_TERMS",
                message=f"Read the provider's terms. If you accept them, add {provider} to ACCEPTED_PROVIDER_TERMS in .env.",
            )
        return None

    async def _india(self, stocks: dict[str, dict[str, str]]) -> tuple[list[LiveQuote], QuoteSource]:
        covers = "Indian stocks and indices"
        blocked = self._unavailable(
            "UPSTOX", covers, enabled=self.settings.UPSTOX_ENABLED, has_key=self.upstox.has_token,
            scope=DataAccessScope.PERSONAL,
        )
        if blocked:
            return [], blocked
        note = ""
        wanted: dict[str, tuple[str, str, str]] = {k: (s, s, e) for k, (s, e) in INDIAN_INDICES.items()}
        try:
            for exchange in ("NSE", "BSE"):
                if stocks[exchange]:
                    keys = await self._upstox_keys(exchange)
                    for symbol, name in stocks[exchange].items():
                        if symbol in keys:
                            wanted[keys[symbol]] = (symbol, name, exchange)
        except Exception as exc:  # Indices do not need the list, so they still work.
            logger.warning("The Upstox instrument list could not be loaded: %s", type(exc).__name__)
            note = "The Upstox stock list could not be loaded, so only indices are shown."
        raw: dict[str, Any] = {}
        names = list(wanted)
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                for i in range(0, len(names), UPSTOX_BATCH):
                    raw.update(await self.upstox.get_market_quotes(instrument_keys=names[i : i + UPSTOX_BATCH]))
        except (IFIException, TimeoutError) as exc:
            message = exc.message if isinstance(exc, IFIException) else "Upstox did not answer in time."
            return [], QuoteSource(provider="UPSTOX", covers=covers, state="ERROR", message=message)
        out = []
        for answer_key, row in raw.items():
            key = row.get("instrument_token") or ""
            if key not in wanted:
                key = answer_key.replace(":", "|", 1)
            price = row.get("last_price")
            if key not in wanted or not price:
                continue
            symbol, name, exchange = wanted[key]
            change = row.get("net_change")
            out.append(
                LiveQuote(
                    symbol=symbol, name=name, exchange=exchange, kind="INDEX" if key in INDIAN_INDICES else "STOCK",
                    currency="INR", price=float(price), change=None if change is None else round(float(change), 2),
                    change_pct=_pct(float(price), None if change is None else float(change)),
                    as_of=None if key in INDIAN_INDICES else _millis(row.get("last_trade_time")), source="UPSTOX",
                )
            )
        order = {key: n for n, key in enumerate(s for s, _, _ in wanted.values())}
        out.sort(key=lambda q: order.get(q.symbol, 0))
        return out, QuoteSource(provider="UPSTOX", covers=covers, state="OK", message=note)

    async def _upstox_keys(self, exchange: str) -> dict[str, str]:
        """Upstox names a stock by ISIN. Its public daily list says which symbol that is."""
        now = datetime.now(timezone.utc)
        hit = self._keys.get(exchange)
        if hit and now - hit[0] < INSTRUMENT_LIST_MAX_AGE:
            return hit[1]
        url = UPSTOX_INSTRUMENT_URL.format(exchange=exchange)
        if self._http is not None:
            response = await self._http.get(url)
        else:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS, follow_redirects=True) as client:
                response = await client.get(url)
        response.raise_for_status()

        def read(content: bytes) -> dict[str, str]:
            text = gzip.decompress(content) if content[:2] == b"\x1f\x8b" else content
            return {
                r["trading_symbol"]: r["instrument_key"]
                for r in json.loads(text)
                if r.get("segment") == f"{exchange}_EQ" and r.get("trading_symbol") and r.get("instrument_key")
            }

        keys = await asyncio.to_thread(read, response.content)
        self._keys[exchange] = (now, keys)
        return keys

    async def _us(self, stocks: dict[str, dict[str, str]]) -> tuple[list[LiveQuote], QuoteSource]:
        covers = "US stocks and index funds"
        blocked = self._unavailable(
            "ALPACA", covers, enabled=self.settings.ALPACA_ENABLED, has_key=self.alpaca.has_credentials,
            scope=DataAccessScope.TEAM,
        )
        if blocked:
            return [], blocked
        wanted = {s: (name, "US") for s, name in US_INDEX_FUNDS.items()}
        for exchange in ("NASDAQ", "NYSE"):
            for symbol, name in stocks[exchange].items():
                wanted[symbol] = (US_INDEX_FUNDS.get(symbol, name), exchange)
        raw: dict[str, Any] = {}
        names = list(wanted)
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                for i in range(0, len(names), BATCH):
                    raw.update(await self.alpaca.get_snapshots(symbols=names[i : i + BATCH]))
        except (IFIException, TimeoutError) as exc:
            message = exc.message if isinstance(exc, IFIException) else "Alpaca did not answer in time."
            return [], QuoteSource(provider="ALPACA", covers=covers, state="ERROR", message=message)
        out = []
        for symbol, (name, exchange) in wanted.items():
            row = raw.get(symbol) or {}
            trade = row.get("latestTrade") or {}
            if not trade.get("p"):
                continue
            price = float(trade["p"])
            # Until today's first trade, the newest daily bar is the day of this price, so compare with the one before.
            before = (row.get("prevDailyBar") or {}).get("c")
            change = None if not before else price - float(before)
            out.append(
                LiveQuote(
                    symbol=symbol, name=name, exchange=exchange,
                    kind="INDEX_FUND" if symbol in US_INDEX_FUNDS else "STOCK", currency="USD", price=price,
                    change=None if change is None else round(change, 2), change_pct=_pct(price, change),
                    as_of=datetime.fromisoformat(trade["t"]) if trade.get("t") else None, source="ALPACA",
                )
            )
        return out, QuoteSource(
            provider="ALPACA", covers=covers, state="OK", message="Prices come from one exchange (IEX)."
        )
