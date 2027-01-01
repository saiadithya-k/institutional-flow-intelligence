"""US company records from SEC EDGAR, using the project's existing SEC client and its rate limit."""

import html
import time
from typing import Any
from urllib.parse import quote

from app.core.exceptions import IFIException
from app.global_terminal.sources import SourceClient, SourceError

ITEMS = {
    "1.01": "Material agreement", "1.02": "Agreement ended", "1.05": "Cybersecurity incident", "2.01": "Acquisition or sale",
    "2.02": "Results", "2.03": "New debt", "2.05": "Restructuring", "2.06": "Impairment", "3.01": "Listing notice",
    "4.01": "Auditor change", "5.02": "Officers or directors", "5.03": "Bylaws", "5.07": "Shareholder vote",
    "7.01": "Public statement", "8.01": "Other events",
}


class Companies:
    def __init__(self, *, provider: Any, enabled: bool, client: SourceClient) -> None:
        self.provider = provider
        self.enabled = enabled
        self.client = client
        self._tickers: tuple[float, dict[str, str]] = (0.0, {})
        self._records: dict[str, tuple[float, dict[str, Any]]] = {}

    async def record(self, symbol: str) -> dict[str, Any]:
        if not self.enabled:
            raise SourceError("SEC filings are off. Set SEC_EDGAR_ENABLED=true and your contact email in .env.")
        ticker = symbol.replace(".", "-")
        try:
            loaded, tickers = self._tickers
            if not tickers or time.time() - loaded > 86400:
                answer = await self.provider.client.get_company_tickers()
                tickers = {str(r["ticker"]).upper(): str(r["cik_str"]) for r in answer.values()}
                self._tickers = (time.time(), tickers)
            cik = tickers.get(ticker)
            if cik is None:
                raise SourceError(f"{symbol} is not in the SEC list of US-listed companies. Try a US ticker such as AAPL.")
            at, record = self._records.get(cik, (0.0, {}))
            if not record or time.time() - at > 600:
                record = await self.provider.client.get_company_submissions(cik)
                if len(self._records) >= 50:
                    self._records.clear()
                self._records[cik] = (time.time(), record)
        except IFIException as exc:
            raise SourceError(exc.message) from None
        return record

    @staticmethod
    def filings(record: dict[str, Any]) -> list[dict[str, str]]:
        recent = (record.get("filings") or {}).get("recent") or {}
        cik = int(record["cik"])
        out = []
        for i, accession in enumerate(recent.get("accessionNumber") or []):
            form, document = recent["form"][i], recent["primaryDocument"][i]
            codes = [c for c in str(recent["items"][i]).split(",") if c and c != "9.01"]
            what = ", ".join(ITEMS.get(c, c) for c in codes) if form == "8-K" and codes else recent["primaryDocDescription"][i]
            out.append(
                {
                    "form": form, "date": recent["filingDate"][i], "period": recent["reportDate"][i], "title": what or form,
                    "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{quote(document)}",
                }
            )
        return out

    async def summary(self, name: str) -> dict[str, str] | None:
        """The opening of the closest Wikipedia article. It is a text match, so the title is shown too."""
        found, _ = await self.client.fetch(
            "WIKIPEDIA", "https://en.wikipedia.org/w/api.php", is_owner=False, ttl=86400,
            params={"action": "query", "list": "search", "srsearch": f"{name} company", "format": "json", "srlimit": 1},
        )
        hits = (found.get("query") or {}).get("search") or []
        if not hits:
            return None
        title = str(hits[0]["title"])
        page, _ = await self.client.fetch(
            "WIKIPEDIA", f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'), safe='')}",
            is_owner=False, ttl=86400,
        )
        text = html.unescape(str(page.get("extract") or ""))
        return {"title": title, "text": text, "url": f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'), safe='')}"} if text else None
