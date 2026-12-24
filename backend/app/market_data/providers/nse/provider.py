"""Zero-cost-first NSE/BSE public corporate disclosures provider adapter."""

from datetime import date, datetime, timezone
from typing import Any

import httpx

from app.market_data.domain.enums import AssetClass, InstrumentStatus, Market
from app.market_data.providers.base import MarketDataProvider
from app.market_data.providers.contracts import (
    DiscoveredInstrumentRecord,
    InstrumentDiscoveryPage,
    InstrumentDiscoveryRequest,
    InstrumentMetadataRequest,
    ProviderCapability,
    ProviderHealthInfo,
)
from app.market_data.providers.nse.constants import (
    BSE_BASE_URL,
    DEFAULT_MIN_INTERVAL_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_USER_AGENT,
    NSE_BASE_URL,
    NSE_PUBLIC_PROVIDER_CODE,
)
from app.market_data.providers.nse.gate import NseBseAccessGate
from app.market_data.providers.nse.schemas import (
    ExchangeAvailabilityReport,
    ExchangeDisclosureItem,
)


class NseBsePublicProvider(MarketDataProvider):
    """Provider-independent adapter for official NSE/BSE public corporate disclosures."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        gate: NseBseAccessGate | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self.client = client or httpx.AsyncClient(
            timeout=timeout_seconds,
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Accept": "application/json, text/plain, */*",
            },
        )
        self.gate = gate or NseBseAccessGate(min_interval_seconds=DEFAULT_MIN_INTERVAL_SECONDS)
        self._known_instruments: dict[str, DiscoveredInstrumentRecord] = {}

    @property
    def provider_code(self) -> str:
        return NSE_PUBLIC_PROVIDER_CODE

    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_code=NSE_PUBLIC_PROVIDER_CODE,
            provider_name="NSE/BSE Official Public Corporate Disclosures",
            supported_markets=[Market.INDIA],
            supported_exchanges=["NSE", "BSE"],
            supported_asset_classes=[AssetClass.EQUITY],
            supports_instrument_discovery=True,
            supports_historical_ohlcv=False,
            supports_realtime_stream=False,
            notes="Zero-cost public exchange announcements, financial results, and shareholding disclosures.",
        )

    def register_instrument(self, record: DiscoveredInstrumentRecord) -> None:
        self._known_instruments[record.symbol.upper()] = record

    async def health_check(self) -> ProviderHealthInfo:
        rep = await self.probe_endpoint(
            exchange_code="BSE",
            url=f"{BSE_BASE_URL}/BseIndiaAPI/api/AnnSubCategoryGetData/w?strCat=-1&strPrevDate=20261201&strScrip=543278&strSearch=P&strToDate=20261213&strType=C",
        )
        return ProviderHealthInfo(
            provider_code=NSE_PUBLIC_PROVIDER_CODE,
            is_healthy=rep.available,
            status_message=rep.limitation_reason or "OK",
            checked_at=datetime.now(timezone.utc),
        )

    async def probe_endpoint(self, *, exchange_code: str, url: str) -> ExchangeAvailabilityReport:
        await self.gate.wait_for_slot()
        try:
            resp = await self.client.get(url)
            return self.gate.record_status(
                source_code=NSE_PUBLIC_PROVIDER_CODE,
                exchange_code=exchange_code,
                endpoint=url,
                status_code=resp.status_code,
            )
        except Exception as exc:
            return self.gate.record_status(
                source_code=NSE_PUBLIC_PROVIDER_CODE,
                exchange_code=exchange_code,
                endpoint=url,
                status_code=None,
                error=str(exc),
            )

    async def fetch_bse_announcements(
        self,
        *,
        scrip_code: str,
        symbol: str,
        from_date: date,
        to_date: date,
    ) -> tuple[list[ExchangeDisclosureItem], ExchangeAvailabilityReport]:
        """Fetch official BSE corporate announcements for a scrip without bypassing restrictions."""
        url = (
            f"{BSE_BASE_URL}/BseIndiaAPI/api/AnnSubCategoryGetData/w"
            f"?strCat=-1&strPrevDate={from_date:%Y%m%d}&strScrip={scrip_code}"
            f"&strSearch=P&strToDate={to_date:%Y%m%d}&strType=C"
        )
        await self.gate.wait_for_slot()
        try:
            resp = await self.client.get(url)
            rep = self.gate.record_status(
                source_code=NSE_PUBLIC_PROVIDER_CODE,
                exchange_code="BSE",
                endpoint=url,
                status_code=resp.status_code,
            )
            if not rep.available:
                return [], rep
            data: dict[str, Any] = resp.json()
            rows = data.get("Table", []) if isinstance(data, dict) else []
            items: list[ExchangeDisclosureItem] = []
            for row in rows:
                news_id = str(row.get("NEWSID") or row.get("AttachmentName") or "")
                headline = str(row.get("HEADLINE") or row.get("NEWSSUB") or "BSE Announcement")
                dt_raw = str(row.get("NEWS_DT") or "")[:10]
                try:
                    pub_dt = date.fromisoformat(dt_raw)
                except ValueError:
                    pub_dt = to_date
                items.append(
                    ExchangeDisclosureItem(
                        exchange_code="BSE",
                        symbol=symbol.upper(),
                        scrip_code=scrip_code,
                        filing_type="CORPORATE_ANNOUNCEMENT",
                        document_identifier=news_id or f"BSE-{scrip_code}-{pub_dt.isoformat()}",
                        title=headline[:500],
                        publication_date=pub_dt,
                        source_url=url,
                        source_name="BSE India Official Corporate Announcements",
                        raw_metadata=dict(row),
                    )
                )
            return items, rep
        except Exception as exc:
            rep = self.gate.record_status(
                source_code=NSE_PUBLIC_PROVIDER_CODE,
                exchange_code="BSE",
                endpoint=url,
                status_code=None,
                error=str(exc),
            )
            return [], rep

    async def probe_nse_corporate_endpoint(self, *, symbol: str) -> ExchangeAvailabilityReport:
        url = f"{NSE_BASE_URL}/api/corporate-announcements?index=equities&symbol={symbol.upper()}"
        return await self.probe_endpoint(exchange_code="NSE", url=url)

    async def discover_instruments(
        self, request: InstrumentDiscoveryRequest
    ) -> InstrumentDiscoveryPage:
        items = [
            rec
            for rec in self._known_instruments.values()
            if rec.exchange_code == request.exchange_code.upper()
        ]
        return InstrumentDiscoveryPage(
            items=items[: request.page_size],
            page=request.page,
            page_size=request.page_size,
            total_count=len(items),
            has_next=False,
        )

    async def get_instrument_metadata(
        self, request: InstrumentMetadataRequest
    ) -> DiscoveredInstrumentRecord | None:
        return self._known_instruments.get(request.symbol.upper())

