"""Small answers in the format of each outside source, so tests and screen checks need no internet."""

from datetime import date, datetime, timedelta, timezone
import json
import math
from types import SimpleNamespace

import httpx

COLUMNS = ("t", "o", "h", "l", "c", "v")


def sdmx(series: dict[str, tuple[str, list[float]]], dim: str, periods: list[str]) -> dict:
    return {
        "data": {
            "dataSets": [{"series": {str(i): {"observations": {str(j): [v] for j, v in enumerate(vals)}} for i, (_, vals) in enumerate(series.values())}}],
            "structure": {"dimensions": {"series": [{"id": dim, "values": [{"id": k, "name": n} for k, (n, _) in series.items()]}], "observation": [{"values": [{"id": p} for p in periods]}]}},
        }
    }


def _bars(start: float, step: int, count: int = 300) -> list[list[float]]:
    now = datetime.now(timezone.utc).timestamp() // step * step
    out = []
    for i in range(count):
        price = start * (1 + 0.08 * math.sin(i / 17 + start % 5) + i * 0.0006 + 0.01 * math.sin(i * 1.7 + start % 7) + 0.004 * math.sin(i * i * (1 + start % 3)))
        out.append([now - (count - 1 - i) * step, price * 0.997, price * 1.011, price * 0.988, price, 1000 + 400 * math.sin(i)])
    return out


XYZ = {"SP500": (6900, 6850, 9e8), "XYZ100": (25400, 25500, 7e8), "JP225": (50400, 50000, 6e7), "NIFTY": (26100, 26000, 4e7), "GOLD": (4300, 4250, 5e8), "SILVER": (72, 73, 2e8), "CL": (61.2, 62, 9e7),
       "NVDA": (188, 181, 4e8), "TSLA": (440, 452, 3e8), "AAPL": (271, 270, 1e8), "SMH": (360, 352, 2e7), "OPENAI": (900, 880, 3e6), "DXY": (98.1, 98.3, 1e6)}
CORE = {"BTC": (88000, 87000, 3e9), "ETH": (2970, 3010, 1e9), "SOL": (125, 122, 4e8), "XRP": (1.87, 1.9, 1e8)}


def answer(request: httpx.Request) -> httpx.Response:  # noqa: C901, PLR0911, PLR0912
    host, path, q = request.url.host, request.url.path, request.url.params
    today = datetime.now(timezone.utc).date()
    ok = lambda data: httpx.Response(200, json=data)  # noqa: E731
    text = lambda data: httpx.Response(200, text=data)  # noqa: E731
    if host == "api.hyperliquid.xyz":
        ask = json.loads(request.content)
        if ask["type"] == "candleSnapshot":
            r = ask["req"]
            name = r["coin"].split(":")[-1]
            step = {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}[r["interval"]]
            return ok([dict(zip(COLUMNS, [b[0] * 1000, *map(str, b[1:])])) for b in _bars({**XYZ, **CORE}[name][0], step)])
        book, prefix = (XYZ, "xyz:") if ask.get("dex") else (CORE, "")
        return ok([{"universe": [{"name": prefix + s} for s in book] + [{"name": "OLD", "isDelisted": True}]},
                   [{"markPx": str(a), "prevDayPx": str(b), "dayNtlVlm": str(v), "openInterest": "1000", "funding": "0.0000125"} for a, b, v in book.values()] + [{"markPx": "1"}]])
    if host == "api.kraken.com":
        if path.endswith("OHLC"):
            return ok({"error": [], "result": {"X": [[b[0], *map(str, b[1:5]), "1", str(b[5]), 1] for b in _bars(1.17, int(q["interval"]) * 60)], "last": 1}})
        one = lambda p, o: {"a": [str(p * 1.0001)], "b": [str(p * 0.9999)], "c": [str(p), "1"], "v": ["1", "20"], "p": ["1", str(p)], "o": str(o)}  # noqa: E731
        if q.get("asset_class"):
            return ok({"error": [], "result": {"MSFTxUSD": one(480, 470), "junk": one(1, 1)}})
        known = {"EURUSD": ("XXBTZUSD".replace("XXBT", "ZEUR"), 1.17, 1.172), "USDJPY": ("ZUSDZJPY", 156.0, 155.5), "XBTUSD": ("XXBTZUSD", 88010.0, 87000.0)}
        return ok({"error": [], "result": {known[p][0]: one(*known[p][1:]) for p in q["pair"].split(",") if p in known} or {"Y": one(3000, 2990)}})
    if host == "data-api.binance.vision":
        if path.endswith("klines"):
            return ok([[b[0] * 1000, *map(str, b[1:])] for b in _bars(88000, 86400)])
        return ok([{"symbol": f"{s}USDT", "lastPrice": str(p), "priceChangePercent": str((p / o - 1) * 100), "quoteVolume": str(v)} for s, (p, o, v) in CORE.items()])
    if host == "api.bybit.com":
        return ok({"result": {"list": [{"symbol": "BTCUSDT", "lastPrice": "88020", "fundingRate": "0.0001", "fundingIntervalHour": "8", "openInterestValue": "5000000000"}]}})
    if host == "api.exchange.coinbase.com":
        return ok({"price": "88015"})
    if host == "api.frankfurter.dev":
        rates = {"INR": 90.0, "EUR": 0.85, "GBP": 0.74, "JPY": 156.0, "CHF": 0.79, "CAD": 1.37, "AUD": 1.5, "CNY": 7.0, "SGD": 1.29}
        if path.endswith("latest"):
            return ok({"base": "USD", "date": str(today), "rates": rates})
        code = q["symbols"]
        return ok({"rates": {str(today - timedelta(days=d)): {code: rates.get(code, 1.0) * (1 + 0.02 * math.sin(d / 20))} for d in range(300)}})
    if host == "open.er-api.com":
        return ok({"rates": {"USD": 1, "INR": 90.0, "AED": 3.67}})
    if host == "api.gold-api.com":
        return ok({"price": 4310.0})
    if host == "markets.newyorkfed.org":
        if "sofr" in path:
            return ok({"refRates": [{"effectiveDate": str(today - timedelta(days=d)), "percentRate": 3.7 + 0.1 * math.sin(d / 9)} for d in range(250)]})
        return ok({"refRates": [{"type": "EFFR", "percentRate": 3.64, "volumeInBillions": 90, "effectiveDate": str(today)}, {"type": "SOFR", "percentRate": 3.7, "volumeInBillions": 3100, "effectiveDate": str(today)}, {"type": "SOFRAI"}]})
    if host == "api.fiscaldata.treasury.gov":
        if "debt_to_penny" in path:
            return ok({"data": [{"tot_pub_debt_out_amt": "38500000000000.12", "record_date": str(today)}]})
        return ok({"data": [{"auction_date": str(today), "security_type": "Note", "security_term": "10-Year", "bid_to_cover_ratio": "2.5", "offering_amt": "42000000000", "high_yield": "4.12"}, {"auction_date": str(today), "security_type": "Bill", "security_term": "4-Week", "bid_to_cover_ratio": "null", "offering_amt": "null", "high_yield": "null", "high_investment_rate": "3.6"}]})
    if host == "home.treasury.gov":
        year = int(q["field_tdr_date_value"])
        if year == today.year and today.timetuple().tm_yday < 3:
            return text("Date\n")
        days = [date(year, 1, 1) + timedelta(days=i) for i in range(365)]
        return text('Date,"1 Mo","3 Mo","2 Yr","10 Yr","30 Yr"\n' + "\n".join(f"{d:%m/%d/%Y},3.7,3.6,3.5,4.1,4.8" for d in reversed(days) if d <= today))
    if host == "www.treasurydirect.gov":
        return ok([{"auctionDate": f"{today + timedelta(days=5)}T00:00:00", "securityType": "Bill", "securityTerm": "13-Week", "offeringAmount": "86000000000"}])
    if host == "data-api.ecb.europa.eu":
        return ok(sdmx({"SR_3M": ("", [2.0]), "SR_2Y": ("", [2.1]), "SR_10Y": ("", [2.8]), "SR_30Y": ("", [3.3])}, "DATA_TYPE_FM", [str(today)]))
    if host == "www.bankofcanada.ca":
        return ok({"observations": [{"d": str(today), "V39079": {"v": "2.25"}}]})
    if host == "data.norges-bank.no":
        return ok(sdmx({"NO": ("Norway", [4.0])}, "X", [str(today)]))
    if host == "api.bcb.gov.br":
        return ok([{"data": "01/01/2027", "valor": "15.00"}])
    if host == "stats.bis.org":
        return ok(sdmx({"IN": ("India", [5.25]), "US": ("United States", [3.625]), "TR": ("Türkiye", [38.0])}, "REF_AREA", [str(today)]))
    if host == "sdmx.oecd.org":
        return ok(sdmx({"IND": ("India", [99.1, 99.4, 99.9, 100.3]), "USA": ("United States", [100.2, 100.1, 100, 99.9])}, "REF_AREA", ["2026-07", "2026-08", "2026-09", "2026-10"]))
    if host == "ec.europa.eu":
        return ok({"dimension": {"geo": {"category": {"index": {"DE": 0, "FR": 1}, "label": {"DE": "Germany", "FR": "France"}}}, "time": {"category": {"index": {"2026-11": 0}}}}, "value": {"0": 2.3, "1": 0.9}})
    if host == "api.worldbank.org":
        names = {"IND": ("IN", "India", "South Asia"), "USA": ("US", "United States", "North America")}
        if path == "/v2/country":
            return ok([{}, [{"id": k, "iso2Code": a, "name": n, "region": {"value": r}} for k, (a, n, r) in names.items()] + [{"id": "WLD", "iso2Code": "1W", "name": "World", "region": {"value": "Aggregates"}}]])
        if "/all/" in path:
            return ok([{}, [{"countryiso3code": k, "value": v, "date": "2025"} for k, v in (("IND", 6.5), ("USA", 2.1))]])
        return ok([{}, [{"date": str(y), "value": 5 + 2 * math.sin(y)} for y in range(2025, 1990, -1)] + [{"date": "1989", "value": None}]])
    if host == "www.imf.org":
        code, country = path.split("/")[-2:]
        return ok({"values": {code: {country: {str(y): 6.1 for y in range(2020, 2032)}}}})
    if host == "api.bls.gov":
        rows = [{"year": str(y), "period": f"M{m:02d}", "value": str(300 + (y - 2018) * 9 + m * 0.7)} for y in range(2018, 2027) for m in range(1, 13)]
        return ok({"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": s, "data": rows + [{"year": "2026", "period": "M13", "value": "1"}]} for s in json.loads(request.content)["seriesid"]]}})
    if host == "www.federalreserve.gov" and path.endswith("fomccalendars.htm"):
        day = today + timedelta(days=20)
        return text(f'<h4><a id="1">{day.year} FOMC Meetings</a></h4><div class="fomc-meeting__month col"><strong>{day:%B}</strong></div><div class="fomc-meeting__date col">{day.day}*</div>')
    if host == "www.ecb.europa.eu" and "calendars" in path:
        return text(f"<dt>{today + timedelta(days=30):%d/%m/%Y}</dt><dd>Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 2), followed by press conference</dd>")
    if host == "www.bankofengland.co.uk" and "upcoming" in path:
        day = today + timedelta(days=(3 - today.weekday()) % 7 + 14)
        return text(f"<h2>{day.year} confirmed dates</h2><td>Thursday {day.day} {day:%B}</td>")
    if path.endswith(".ics"):
        return text(f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Gross Domestic\r\n  Product\\, third\r\nDTSTART;TZID=US-Eastern:{today + timedelta(days=9):%Y%m%d}T083000\r\nEND:VEVENT\r\n")
    if host == "date.nager.at":
        if "NextPublic" in path:
            return ok([{"date": str(today + timedelta(days=2)), "countryCode": "JP", "name": "Bank Holiday"}])
        return ok([{"date": f"{today.year}-12-25", "countryCode": path[-2:], "name": "Christmas", "global": True, "types": ["Public"]}])
    if host in ("www.rbi.org.in", "www.federalreserve.gov", "www.ecb.europa.eu", "www.bankofengland.co.uk", "www.boj.or.jp", "www.cftc.gov", "www.bis.org"):
        return text('<rss><item><title><![CDATA[Rates &amp; <b>policy</b>]]></title><link>https://example.org/a?x=1&amp;y=2</link><pubDate>Thu, 31 Dec 2026 10:00:00 GMT</pubDate></item>'
                    '<item><title>Bad link</title><link>javascript:alert(1)</link><pubDate>Thu, 31 Dec 2026 10:00:00 GMT</pubDate></item></rss>')
    if host == "nsearchives.nseindia.com":
        if path.endswith(".csv"):
            return text("SYMBOL,NAME OF COMPANY, SERIES\nRELIANCE,Reliance Industries Limited,EQ\nTCS,Tata Consultancy Services Limited,EQ\n")
        now = datetime.now(timezone.utc) + timedelta(hours=5.5)
        rows = {
            "Online_announcements": [("Reliance Industries Limited", "RELIANCE", "Reliance Industries Limited has informed the Exchange about Resignation of Statutory Auditor"), ("Reliance Industries Limited", "RELIANCE", "Reliance Industries Limited has informed the Exchange about Resignation of Statutory Auditor"),
                                     ("Tata Consultancy Services Limited", "TCS", "Bagged a new order worth Rs 900 crore"), ("Small Co Ltd", "SMALLCO", "Analysts/Institutional Investor Meet"), ("X Ltd", "XCO", "General updates")],
            "Board_Meetings": [("Tata Consultancy Services Limited", "TCS", "Financial Results |Meeting Date: 14-Jan-2027")],
            "Corporate_action": [("Reliance Industries Limited", "RELIANCE", "Interim Dividend Rs 5 |Ex-Date: 20-Jan-2027")],
        }.get(path.split("/")[-1][:-4], [])
        return text("<rss><channel><title>NSE</title>" + "".join(f"<item><title>{c}</title><link>https://nsearchives.nseindia.in/corporate/{s}_31122026220428_a.pdf</link><description>{d}</description><pubDate>{now:%d-%b-%Y %H:%M:%S}</pubDate></item>" for c, s, d in rows) + "</channel></rss>")
    if host == "news.google.com":
        return text("<rss><item><title>Shares rise - after results - Example Times</title><link>https://news.google.com/rss/articles/1</link><pubDate>Thu, 31 Dec 2026 10:00:00 GMT</pubDate></item></rss>")
    if host in ("www.livemint.com", "www.thehindubusinessline.com"):
        return text("<rss><item><title>Market story from "+host+"</title><link>https://example.com/m</link><pubDate>Thu, 31 Dec 2026 10:00:00 +0530</pubDate></item></rss>")
    if host == "www.sebi.gov.in":
        return text("<rss><item><title>SEBI order</title><link>https://www.sebi.gov.in/x.html</link><pubDate>31 Dec, 2026 +0530</pubDate></item></rss>")
    if host == "www.federalregister.gov":
        return ok({"results": [{"title": "A rule", "html_url": "https://www.federalregister.gov/d/1", "publication_date": str(today)}]})
    if host == "api.gdeltproject.org":
        return ok({"articles": [{"title": "Sensex closes higher", "url": "https://example.com/1", "seendate": f"{today:%Y%m%d}T010000Z", "domain": "example.com"}, {"title": "Bad <img src=x onerror=alert(1)>", "url": "javascript:alert(1)", "seendate": f"{today:%Y%m%d}T010000Z", "domain": "x"}]})
    if host == "hn.algolia.com":
        return ok({"hits": [{"title": "A story", "url": None, "objectID": "42", "created_at_i": 1798700000}]})
    if host == "en.wikipedia.org":
        return ok({"query": {"search": [{"title": "Apple Inc."}]}}) if path.endswith("api.php") else ok({"extract": "Apple Inc. is an American technology company."})
    if host == "cdn.finra.org":
        return text("Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n20261231|AAPL|4000000|1000|10000000|Q\n20261231|TSLA|9000000|1000|15000000|Q\n")
    if host == "api.open-meteo.com":
        return ok({"daily": {k: [v + math.sin(i) for i in range(14)] for k, v in (("temperature_2m_mean", 14), ("temperature_2m_max", 21), ("temperature_2m_min", 7), ("precipitation_sum", 1))}})
    if host == "api.manifold.markets":
        return ok([{"question": "Will the Fed cut in March?", "url": "https://manifold.markets/x", "probability": 0.41, "outcomeType": "BINARY", "closeTime": 1801000000000}, {"question": "Other", "outcomeType": "MULTI"}])
    if host == "api.coingecko.com":
        if path.endswith("global"):
            return ok({"data": {"total_market_cap": {"usd": 3e12}, "total_volume": {"usd": 9e10}, "market_cap_percentage": {"btc": 58.9, "eth": 11.9}, "market_cap_change_percentage_24h_usd": 0.7}})
        return ok([{"market_cap_rank": 1, "symbol": "btc", "name": "Bitcoin", "current_price": 88000, "price_change_percentage_24h_in_currency": 1.1, "price_change_percentage_7d_in_currency": -2, "market_cap": 1.75e12, "total_volume": 3e10}])
    if host == "api.llama.fi":
        return ok([{"name": "Ethereum", "tvl": 7e10}, {"name": "Solana", "tvl": 9e9}]) if path.endswith("chains") else ok({"total24h": 9e9})
    if host == "stablecoins.llama.fi":
        return ok({"peggedAssets": [{"symbol": "USDT", "pegType": "peggedUSD", "circulating": {"peggedUSD": 1.87e11}, "circulatingPrevWeek": {"peggedUSD": 1.86e11}}]})
    if host == "mempool.space":
        return text("930123") if path.endswith("height") else ok({"fastestFee": 3})
    if host == "api.alternative.me":
        return ok({"data": [{"value": str(30 + d), "value_classification": "Fear", "timestamp": str(1798700000 - d * 86400)} for d in range(30)]})
    if host == "www.deribit.com":
        if "volatility" in path:
            return ok({"result": {"data": [[1796000000000 + i * 43200000, 0, 0, 0, 45 + i % 5] for i in range(60)]}})
        end = today + timedelta(days=28)
        rows = []
        base = {"USDC": "SOL_USDC"}.get(q["currency"], q["currency"])
        for strike in range(70000, 110001, 4000):
            for side in "CP":
                rows.append({"instrument_name": f"{base}-{end.day}{end:%b%y}-{strike}-{side}".upper(), "underlying_price": 88200, "mark_iv": 42 + abs(strike - 88000) / 3000, "bid_price": 0.02, "ask_price": 0.021, "open_interest": 120.5})
        return ok({"result": rows})
    return httpx.Response(404)


class FakeSec:
    """The two SEC calls the terminal makes."""

    async def get_company_tickers(self) -> dict:
        return {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}

    async def get_company_submissions(self, cik: str) -> dict:
        return {
            "cik": "0000320193", "name": "Apple Inc.", "tickers": ["AAPL"], "exchanges": ["Nasdaq"], "sicDescription": "Electronic Computers", "fiscalYearEnd": "0926",
            "addresses": {"business": {"city": "CUPERTINO", "stateOrCountryDescription": "CA"}}, "formerNames": [],
            "filings": {"recent": {"accessionNumber": [f"0000320193-26-{i:06d}" for i in range(1, 6)], "form": ["8-K", "10-K", "SCHEDULE 13G/A", "8-K", "8-K"], "filingDate": ["2026-12-01", "2026-10-30", "2026-02-10", "2026-09-30", "2026-07-30"], "reportDate": ["2026-12-01", "2026-09-26", "", "", ""],
                                   "primaryDocument": ["a.htm", "k 10.htm", "x.xml", "b.htm", "c.htm"], "primaryDocDescription": ["8-K", "10-K", "", "", ""], "items": ["2.02,9.01", "", "", "2.02", "2.02"]}},
        }


MORE = ("HDFCBANK", "ICICIBANK", "SBIN", "ITC", "LT", "BHARTIARTL", "AXISBANK")


class FakeOwnPrices:
    async def latest(self, *, watched: object = ()) -> SimpleNamespace:
        q = lambda s, n, k, c, p, d, src, e: SimpleNamespace(symbol=s, name=n, kind=k, currency=c, price=p, change_pct=d, source=src, exchange=e)  # noqa: E731
        return SimpleNamespace(items=[q("NIFTY 50", "NIFTY 50", "INDEX", "INR", 26150.0, 0.4, "UPSTOX", "NSE"), q("RELIANCE", "Reliance Industries", "STOCK", "INR", 1560.0, -0.8, "UPSTOX", "NSE"), q("TCS", "TCS", "STOCK", "INR", 3200.0, 0.1, "UPSTOX", "NSE"), q("INFY", "INFY", "STOCK", "INR", 1600.0, 0.1, "UPSTOX", "NSE"), *(q(n, n, "STOCK", "INR", 500.0 + 37 * i, 0.1, "UPSTOX", "NSE") for i, n in enumerate(MORE)), q("SPY", "S&P 500 fund", "INDEX_FUND", "USD", 688.0, 0.2, "ALPACA", "US")])

    async def candles(self, *, symbol: str, exchange: str, source: str, interval: str) -> list[list[float]]:
        return _bars({"NIFTY 50": 26150.0, "RELIANCE": 1560.0, "TCS": 3201.0, "INFY": 1603.0, **{n: 500.0 + 37 * i for i, n in enumerate(MORE)}}.get(symbol, 688.0), {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}[interval])


FAKE_TRANSPORT = httpx.MockTransport(answer)
