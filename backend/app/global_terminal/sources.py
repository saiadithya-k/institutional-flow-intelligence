"""The only outside addresses the Global Terminal may contact, and the client that contacts them.

Rules: HTTPS only, hosts from a fixed list, no redirect to another host, a size limit, a time
limit, and no address that comes from a user. Answers are cached, one request per address runs
at a time, and an old answer is used (and marked) when a source fails.
"""

import asyncio
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
import json
import logging
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

logger = logging.getLogger(__name__)

MAX_BYTES = 12 * 1024 * 1024
MAX_REDIRECTS = 3
MAX_CACHE_ENTRIES = 300
MAX_CACHE_BYTES = 150 * 1024 * 1024
KEEP_OLD_SECONDS = 24 * 3600
FAILURE_PAUSE_SECONDS = 20.0
MAX_PARALLEL_PER_SOURCE = 4
USER_AGENT = "IFI-Terminal/1.0 (personal research)"


@dataclass(frozen=True)
class Source:
    name: str
    provides: str
    home: str
    hosts: tuple[str, ...]
    # Public data from governments and open projects is on by default. Commercial services have
    # their own terms, so the owner must accept each one, and only the owner sees their data.
    needs_acceptance: bool = False
    terms: str = ""
    # News feeds made for personal feed readers: on for the owner, never shown to other users.
    personal: bool = False


SOURCES: dict[str, Source] = {
    "NYFED": Source("Federal Reserve Bank of New York", "SOFR, EFFR and repo rates", "https://markets.newyorkfed.org", ("markets.newyorkfed.org",)),
    "FISCAL": Source("US Treasury Fiscal Data", "Auction results and US debt", "https://fiscaldata.treasury.gov", ("api.fiscaldata.treasury.gov",)),
    "TREASURY": Source("US Treasury", "Daily yield curve", "https://home.treasury.gov", ("home.treasury.gov",)),
    "TREASURYDIRECT": Source("TreasuryDirect", "Upcoming auctions", "https://www.treasurydirect.gov", ("www.treasurydirect.gov",)),
    "ECB": Source("European Central Bank", "Euro area yield curve, meetings, press", "https://data.ecb.europa.eu", ("data-api.ecb.europa.eu", "www.ecb.europa.eu")),
    "BOC": Source("Bank of Canada", "Canada yields and policy rate", "https://www.bankofcanada.ca", ("www.bankofcanada.ca",)),
    "NORGES": Source("Norges Bank", "Norway policy rate", "https://www.norges-bank.no", ("data.norges-bank.no",)),
    "BCB": Source("Banco Central do Brasil", "Selic and inflation", "https://www.bcb.gov.br", ("api.bcb.gov.br",)),
    "BIS": Source("Bank for International Settlements", "Policy rates of 40+ central banks, press", "https://data.bis.org", ("stats.bis.org", "www.bis.org")),
    "WORLDBANK": Source("World Bank", "GDP, inflation, jobs and debt by country", "https://data.worldbank.org", ("api.worldbank.org",)),
    "IMF": Source("IMF", "World Economic Outlook forecasts", "https://www.imf.org", ("www.imf.org",)),
    "OECD": Source("OECD", "Leading indicators", "https://data-explorer.oecd.org", ("sdmx.oecd.org",)),
    "EUROSTAT": Source("Eurostat", "EU inflation", "https://ec.europa.eu/eurostat", ("ec.europa.eu",)),
    "BLS": Source("US Bureau of Labor Statistics", "US inflation, jobs and wages", "https://www.bls.gov", ("api.bls.gov", "www.bls.gov")),
    "BEA": Source("US Bureau of Economic Analysis", "US release calendar", "https://www.bea.gov", ("www.bea.gov",)),
    "FED": Source("Federal Reserve", "Meeting calendar and press", "https://www.federalreserve.gov", ("www.federalreserve.gov",)),
    "BOE": Source("Bank of England", "Meeting calendar and press", "https://www.bankofengland.co.uk", ("www.bankofengland.co.uk",)),
    "RBI": Source("Reserve Bank of India", "Press releases", "https://www.rbi.org.in", ("www.rbi.org.in", "rbi.org.in")),
    "BOJ": Source("Bank of Japan", "News", "https://www.boj.or.jp/en/", ("www.boj.or.jp",)),
    "CFTC": Source("CFTC", "Press releases", "https://www.cftc.gov", ("www.cftc.gov",)),
    "FEDREG": Source("Federal Register", "US rules and notices", "https://www.federalregister.gov", ("www.federalregister.gov",)),
    "GDELT": Source("GDELT", "World news search", "https://www.gdeltproject.org", ("api.gdeltproject.org",)),
    "HN": Source("Hacker News (Algolia)", "Technology and markets stories", "https://news.ycombinator.com", ("hn.algolia.com",)),
    "WIKIPEDIA": Source("Wikipedia", "Company summaries (CC BY-SA)", "https://www.wikipedia.org", ("en.wikipedia.org",)),
    "NAGER": Source("Nager.Date", "Public holidays", "https://date.nager.at", ("date.nager.at",)),
    "FRANKFURTER": Source("Frankfurter (ECB rates)", "Daily exchange rates and history", "https://frankfurter.dev", ("api.frankfurter.dev",)),
    "NSE": Source("NSE India (public feeds)", "Company announcements, results dates, dividends and the list of companies", "https://www.nseindia.com/rss-feed", ("nsearchives.nseindia.com", "nsearchives.nseindia.in")),
    "SEBI": Source("SEBI", "Orders and press releases of India's regulator", "https://www.sebi.gov.in", ("www.sebi.gov.in",)),
    "GOOGLENEWS": Source("Google News", "Headlines about a company, with links to each publisher", "https://news.google.com", ("news.google.com",), personal=True),
    "MINT": Source("Mint", "Indian market headlines", "https://www.livemint.com/rss", ("www.livemint.com",), personal=True),
    "BUSINESSLINE": Source("The Hindu BusinessLine", "Indian market headlines", "https://www.thehindubusinessline.com/rssfeeds/", ("www.thehindubusinessline.com",), personal=True),
    "HYPERLIQUID": Source("Hyperliquid", "Tracking prices of world indices, commodities, stocks and crypto", "https://hyperliquid.xyz", ("api.hyperliquid.xyz",), True, "https://app.hyperliquid.xyz/terms"),
    "KRAKEN": Source("Kraken", "Live exchange rates and tokenized US stocks", "https://www.kraken.com", ("api.kraken.com",), True, "https://www.kraken.com/legal"),
    "BINANCE": Source("Binance (spot)", "Crypto prices and candles", "https://www.binance.com", ("data-api.binance.vision",), True, "https://www.binance.com/en/terms"),
    "ERAPI": Source("ExchangeRate-API (open)", "About 160 currencies, daily", "https://www.exchangerate-api.com", ("open.er-api.com",), True, "https://www.exchangerate-api.com/terms"),
    "BYBIT": Source("Bybit", "Crypto funding and open interest", "https://www.bybit.com", ("api.bybit.com",), True, "https://www.bybit.com/en/terms-service/information"),
    "COINBASE": Source("Coinbase", "Crypto spot prices", "https://www.coinbase.com", ("api.exchange.coinbase.com",), True, "https://www.coinbase.com/legal/user_agreement"),
    "DERIBIT": Source("Deribit", "Crypto options and volatility", "https://www.deribit.com", ("www.deribit.com",), True, "https://www.deribit.com/kb/terms-of-service"),
    "COINGECKO": Source("CoinGecko", "Crypto market values", "https://www.coingecko.com", ("api.coingecko.com",), True, "https://www.coingecko.com/en/api_terms"),
    "DEFILLAMA": Source("DefiLlama", "DeFi value, stablecoins, DEX volume", "https://defillama.com", ("api.llama.fi", "stablecoins.llama.fi"), True, "https://defillama.com/terms"),
    "MEMPOOL": Source("mempool.space", "Bitcoin fees and hashrate", "https://mempool.space", ("mempool.space",), True, "https://mempool.space/terms-of-service"),
    "ALTERNATIVE": Source("alternative.me", "Crypto Fear and Greed index", "https://alternative.me/crypto/fear-and-greed-index/", ("api.alternative.me",), True, "https://alternative.me/crypto/fear-and-greed-index/"),
    "GOLDAPI": Source("gold-api.com", "Metal spot prices", "https://gold-api.com", ("api.gold-api.com",), True, "https://gold-api.com"),
    "FINRA": Source("FINRA", "Daily short sale volume", "https://www.finra.org", ("cdn.finra.org",), True, "https://www.finra.org/terms-of-use"),
    "OPENMETEO": Source("Open-Meteo", "Weather forecasts (non-commercial use)", "https://open-meteo.com", ("api.open-meteo.com",), True, "https://open-meteo.com/en/terms"),
    "MANIFOLD": Source("Manifold", "Prediction markets with play money", "https://manifold.markets", ("api.manifold.markets",), True, "https://docs.manifold.markets/terms-and-conditions"),
}


class SourceError(Exception):
    """A source could not be used. The text is safe to show."""


class SourceNotAccepted(SourceError):
    """The owner has not accepted this source's terms, or the user is not the owner."""


@dataclass
class _Entry:
    value: Any
    at: float
    size: int


class SourceClient:
    """Fetches from the listed sources only."""

    def __init__(
        self,
        *,
        accepted: list[str],
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        names = {a.strip().upper() for a in accepted if a.strip()}
        self.accepted = {k for k in names if k in SOURCES and SOURCES[k].needs_acceptance}
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(15.0, connect=8.0),
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
            limits=httpx.Limits(max_connections=30),
        )
        self._clock = clock
        self._cache: OrderedDict[str, _Entry] = OrderedDict()
        self._bytes = 0
        self._running: dict[str, asyncio.Task[Any]] = {}
        self._failed: dict[str, tuple[float, str]] = {}
        self._slots = {code: asyncio.Semaphore(MAX_PARALLEL_PER_SOURCE) for code in SOURCES}
        self.status: dict[str, dict[str, Any]] = {k: {"state": "UNUSED", "at": None, "error": ""} for k in SOURCES}

    async def aclose(self) -> None:
        for task in list(self._running.values()):
            task.cancel()
        await asyncio.gather(*self._running.values(), return_exceptions=True)
        await self._client.aclose()

    def check(self, code: str, *, is_owner: bool) -> None:
        """Raise if this user may not use this source."""
        source = SOURCES[code]
        if source.personal and not is_owner:
            raise SourceNotAccepted(f"{source.name} is for the owner's personal use only.")
        if not source.needs_acceptance:
            return
        if not is_owner:
            raise SourceNotAccepted(f"{source.name} is for the owner's personal use only.")
        if code not in self.accepted:
            raise SourceNotAccepted(
                f"{source.name} is off. Read its terms ({source.terms}). If you accept them, "
                f"add {code} to GLOBAL_SOURCES_ACCEPTED in .env."
            )

    @staticmethod
    def _checked(code: str, url: str) -> str:
        parts = urlsplit(url)
        allowed = parts.scheme == "https" and parts.hostname in SOURCES[code].hosts
        if not allowed or parts.port not in (None, 443) or parts.username or parts.password:
            raise SourceError(f"{SOURCES[code].name} sent us to an address that is not on the list.")
        return url

    async def fetch(
        self,
        code: str,
        url: str,
        *,
        is_owner: bool,
        ttl: float,
        params: dict[str, Any] | None = None,
        post: dict[str, Any] | None = None,
        text: bool = False,
    ) -> tuple[Any, bool]:
        """Return the answer, and whether it is an old one kept because the source failed."""
        self.check(code, is_owner=is_owner)
        self._checked(code, url)
        key = json.dumps([code, url, params, post, text], sort_keys=True, default=str)
        now = self._clock()
        hit = self._cache.get(key)
        if hit and now - hit.at < ttl:
            self._cache.move_to_end(key)
            return hit.value, False
        failed = self._failed.get(key)
        if failed and now - failed[0] < FAILURE_PAUSE_SECONDS:
            if hit and now - hit.at < KEEP_OLD_SECONDS:
                return hit.value, True
            raise SourceError(failed[1])
        task = self._running.get(key)
        if task is None:
            task = asyncio.create_task(self._load(code, url, params, post, text))
            self._running[key] = task
            task.add_done_callback(lambda _: self._running.pop(key, None))
        try:
            # One user leaving the page must not cancel the request for the others.
            value, size = await asyncio.shield(task)
        except SourceError as exc:
            self.status[code] = {"state": "ERROR", "at": now, "error": str(exc)}
            self._failed[key] = (now, str(exc))
            if len(self._failed) > MAX_CACHE_ENTRIES:
                self._failed.pop(next(iter(self._failed)))
            if hit and now - hit.at < KEEP_OLD_SECONDS:
                return hit.value, True
            raise
        self._failed.pop(key, None)
        self.status[code] = {"state": "OK", "at": now, "error": ""}
        self._store(key, _Entry(value, now, size))
        return value, False

    def _store(self, key: str, entry: _Entry) -> None:
        old = self._cache.pop(key, None)
        self._bytes += entry.size - (old.size if old else 0)
        self._cache[key] = entry
        while self._cache and (len(self._cache) > MAX_CACHE_ENTRIES or self._bytes > MAX_CACHE_BYTES):
            _, gone = self._cache.popitem(last=False)
            self._bytes -= gone.size

    async def _load(
        self, code: str, url: str, params: dict[str, Any] | None, post: dict[str, Any] | None, text: bool
    ) -> tuple[Any, int]:
        name = SOURCES[code].name
        try:
            async with self._slots[code], asyncio.timeout(30):
                body = await self._read(code, url, params, post)
        except SourceError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            raise SourceError(f"{name} did not answer in time.") from None
        except httpx.HTTPError:
            raise SourceError(f"{name} could not be reached from this network.") from None
        decoded = body.decode("utf-8", errors="replace")
        if text:
            return decoded, len(body)
        try:
            return json.loads(decoded), len(body)
        except (ValueError, RecursionError):
            raise SourceError(f"{name} sent an answer that could not be read.") from None

    async def _read(
        self, code: str, url: str, params: dict[str, Any] | None, post: dict[str, Any] | None
    ) -> bytes:
        name = SOURCES[code].name
        for _ in range(MAX_REDIRECTS + 1):
            self._checked(code, url)
            async with self._client.stream("POST" if post is not None else "GET", url, params=params, json=post) as r:
                if r.is_redirect:
                    url, params = urljoin(str(r.url), r.headers.get("location", "")), None
                    continue
                if r.status_code == 429:
                    raise SourceError(f"{name} asked us to slow down. Try again in a minute.")
                if r.status_code >= 400:
                    raise SourceError(f"{name} refused the request (HTTP {r.status_code}).")
                chunks, size = [], 0
                async for chunk in r.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise SourceError(f"{name} sent more data than we accept.")
                    chunks.append(chunk)
                return b"".join(chunks)
        raise SourceError(f"{name} redirected too many times.")
