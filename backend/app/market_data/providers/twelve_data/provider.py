"""TwelveDataProvider implementing MarketDataProvider."""

from datetime import datetime, timezone
from decimal import Decimal
import time
from typing import Any

from app.core.config import Settings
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
from app.market_data.providers.twelve_data.client import TwelveDataClient
from app.market_data.providers.twelve_data.constants import (
    SUPPORTED_INTERVALS,
    TWELVE_DATA_PROVIDER_CODE,
)
from app.market_data.providers.twelve_data.schemas import (
    TwelveDataBar,
    TwelveDataEntitlement,
    TwelveDataQuote,
)
from app.market_data.providers.twelve_data.validators import (
    parse_twelve_data_bar,
    parse_twelve_data_quote,
)


class TwelveDataProvider(MarketDataProvider):
    """Twelve Data REST & WebSocket market-data provider."""

    def __init__(
        self,
        settings: Settings,
        client: TwelveDataClient | None = None,
    ) -> None:
        self.settings = settings
        raw_key = (
            settings.TWELVE_DATA_API_KEY.get_secret_value()
            if settings.TWELVE_DATA_API_KEY
            else None
        )
        self.client = client or TwelveDataClient(
            api_key=raw_key,
            base_url=settings.TWELVE_DATA_BASE_URL,
            timeout_seconds=settings.TWELVE_DATA_REQUEST_TIMEOUT_SECONDS,
            max_retries=settings.TWELVE_DATA_MAX_RETRIES,
            max_credits_per_minute=settings.TWELVE_DATA_MAX_API_CREDITS_PER_MINUTE,
            max_daily_credits=settings.TWELVE_DATA_MAX_DAILY_API_CREDITS,
        )
        self.entitlement = TwelveDataEntitlement(
            daily_credit_limit=settings.TWELVE_DATA_MAX_DAILY_API_CREDITS,
            per_minute_credit_limit=settings.TWELVE_DATA_MAX_API_CREDITS_PER_MINUTE,
        )

    @property
    def provider_code(self) -> str:
        return TWELVE_DATA_PROVIDER_CODE

    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_code=TWELVE_DATA_PROVIDER_CODE,
            provider_name="Twelve Data Market Data",
            version="1.0.0",
            supported_markets=[Market.UNITED_STATES, Market.INDIA, Market.CRYPTO],
            supported_exchanges=["NASDAQ", "NYSE", "NSE"],
            supports_pagination=True,
            supports_incremental_discovery=False,
            is_enabled=self.settings.TWELVE_DATA_ENABLED,
        )

    async def health_check(self) -> ProviderHealthInfo:
        if not self.settings.TWELVE_DATA_ENABLED:
            return ProviderHealthInfo(
                provider_code=TWELVE_DATA_PROVIDER_CODE,
                healthy=False,
                message="Twelve Data provider is disabled (TWELVE_DATA_ENABLED=false).",
            )
        if not self.client.has_api_key:
            return ProviderHealthInfo(
                provider_code=TWELVE_DATA_PROVIDER_CODE,
                healthy=False,
                message="TWELVE_DATA_API_KEY is not configured.",
            )
        start = time.perf_counter()
        try:
            usage = await self.client.get_api_usage()
            self.entitlement.plan_name = str(usage.get("plan_category", "unknown"))
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return ProviderHealthInfo(
                provider_code=TWELVE_DATA_PROVIDER_CODE,
                healthy=True,
                latency_ms=latency_ms,
                message=f"OK (plan={self.entitlement.plan_name})",
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return ProviderHealthInfo(
                provider_code=TWELVE_DATA_PROVIDER_CODE,
                healthy=False,
                latency_ms=latency_ms,
                message=str(exc),
            )

    async def discover_instruments(
        self, request: InstrumentDiscoveryRequest
    ) -> InstrumentDiscoveryPage:
        ex = request.exchange_code.strip().upper()
        data = await self.client.get_stocks(exchange=ex)
        raw_items = data.get("data") or []
        market = Market.INDIA if ex == "NSE" else Market.UNITED_STATES

        records: list[DiscoveredInstrumentRecord] = []
        for item in raw_items:
            sym = str(item.get("symbol") or "").strip().upper()
            if not sym:
                continue
            raw_type = str(item.get("type") or "").upper()
            asset_class = AssetClass.ETF if "ETF" in raw_type else AssetClass.EQUITY
            currency = str(item.get("currency") or ("INR" if market == Market.INDIA else "USD")).upper()
            records.append(
                DiscoveredInstrumentRecord(
                    provider_instrument_id=f"{ex}:{sym}",
                    provider_symbol=sym,
                    exchange_code=ex,
                    market=market,
                    asset_class=asset_class,
                    symbol=sym,
                    trading_symbol=sym,
                    name=item.get("name"),
                    currency=currency,
                    status=InstrumentStatus.ACTIVE,
                    metadata={"provider_exchange": ex, "country": item.get("country")},
                )
            )
        offset = int(request.cursor) if request.cursor else 0
        end = offset + request.page_size
        page = records[offset:end]
        return InstrumentDiscoveryPage(
            records=page,
            next_cursor=str(end) if end < len(records) else None,
            has_more=end < len(records),
            total_available=len(records),
        )

    async def get_instrument_metadata(
        self, request: InstrumentMetadataRequest
    ) -> DiscoveredInstrumentRecord | None:
        target = (request.provider_symbol or request.provider_instrument_id or "").strip().upper()
        if not target:
            return None
        res = await self.client.symbol_search(symbol=target, outputsize=10)
        for item in res.get("data") or []:
            if (
                str(item.get("symbol", "")).upper() == target
                and str(item.get("exchange", "")).upper() == request.exchange_code.strip().upper()
            ):
                ex = request.exchange_code.strip().upper()
                market = Market.INDIA if ex == "NSE" else Market.UNITED_STATES
                return DiscoveredInstrumentRecord(
                    provider_instrument_id=f"{ex}:{target}",
                    provider_symbol=target,
                    exchange_code=ex,
                    market=market,
                    asset_class=AssetClass.EQUITY,
                    symbol=target,
                    trading_symbol=target,
                    name=item.get("instrument_name"),
                    currency=str(item.get("currency") or "USD").upper(),
                    status=InstrumentStatus.ACTIVE,
                )
        return None

    async def fetch_time_series(
        self,
        *,
        symbol: str,
        timeframe: str,
        exchange: str,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        outputsize: int = 100,
    ) -> list[TwelveDataBar]:
        if timeframe not in SUPPORTED_INTERVALS:
            raise ValueError(f"Unsupported Twelve Data interval '{timeframe}'.")
        td_interval = SUPPORTED_INTERVALS[timeframe]
        data = await self.client.get_time_series(
            symbol=symbol,
            interval=td_interval,
            exchange=exchange,
            start_date=start_date.strftime("%Y-%m-%d %H:%M:%S") if start_date else None,
            end_date=end_date.strftime("%Y-%m-%d %H:%M:%S") if end_date else None,
            outputsize=outputsize,
        )
        meta = data.get("meta") or {}
        currency = meta.get("currency")
        values = data.get("values") or []
        return [
            parse_twelve_data_bar(
                v,
                symbol=symbol,
                exchange=exchange,
                currency=currency,
                timeframe=timeframe,
                entitlement_tier=self.entitlement.plan_name,
            )
            for v in values
        ]

    async def fetch_price(self, *, symbol: str, exchange: str | None = None) -> Decimal:
        data = await self.client.get_price(symbol=symbol, exchange=exchange)
        return Decimal(str(data["price"]))

    async def fetch_quote(self, *, symbol: str, exchange: str | None = None) -> TwelveDataQuote:
        data = await self.client.get_quote(symbol=symbol, exchange=exchange)
        return parse_twelve_data_quote(data)
