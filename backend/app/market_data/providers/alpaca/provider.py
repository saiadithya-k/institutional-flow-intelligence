"""AlpacaProvider implementing MarketDataProvider for US equities/ETFs (IEX Basic)."""

from datetime import datetime
import time
from typing import Any

from app.core.config import Settings
from app.market_data.domain.enums import AssetClass, InstrumentStatus, Market
from app.market_data.providers.alpaca.client import AlpacaRestClient
from app.market_data.providers.alpaca.constants import (
    ALPACA_BASIC_FEED,
    ALPACA_PROVIDER_CODE,
    SUPPORTED_ALPACA_TIMEFRAMES,
)
from app.market_data.providers.alpaca.schemas import (
    AlpacaBar,
    AlpacaEntitlement,
    AlpacaQuote,
    AlpacaTrade,
)
from app.market_data.providers.alpaca.validators import (
    assert_iex_feed,
    parse_alpaca_bar,
    parse_alpaca_quote,
    parse_alpaca_trade,
)
from app.market_data.providers.base import MarketDataProvider
from app.market_data.providers.contracts import (
    DiscoveredInstrumentRecord,
    InstrumentDiscoveryPage,
    InstrumentDiscoveryRequest,
    InstrumentMetadataRequest,
    ProviderCapability,
    ProviderHealthInfo,
)


class AlpacaProvider(MarketDataProvider):
    """Alpaca Market Data v2 provider (Basic IEX feed; no brokerage trading)."""

    def __init__(
        self,
        settings: Settings,
        client: AlpacaRestClient | None = None,
    ) -> None:
        self.settings = settings
        api_key = settings.ALPACA_API_KEY.get_secret_value() if settings.ALPACA_API_KEY else None
        api_secret = (
            settings.ALPACA_API_SECRET.get_secret_value() if settings.ALPACA_API_SECRET else None
        )
        self.client = client or AlpacaRestClient(
            api_key=api_key,
            api_secret=api_secret,
            base_url=settings.ALPACA_DATA_BASE_URL,
            timeout_seconds=settings.ALPACA_REQUEST_TIMEOUT_SECONDS,
            max_retries=settings.ALPACA_MAX_RETRIES,
            max_rpm=settings.ALPACA_MAX_HISTORICAL_REQUESTS_PER_MINUTE,
        )
        self.entitlement = AlpacaEntitlement(
            permitted_feed=assert_iex_feed(settings.ALPACA_FEED),
            max_ws_symbols=settings.ALPACA_MAX_WS_SYMBOLS,
            max_historical_rpm=settings.ALPACA_MAX_HISTORICAL_REQUESTS_PER_MINUTE,
        )

    @property
    def provider_code(self) -> str:
        return ALPACA_PROVIDER_CODE

    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_code=ALPACA_PROVIDER_CODE,
            provider_name="Alpaca Market Data v2 (IEX Basic)",
            version="1.0.0",
            supported_markets=[Market.UNITED_STATES],
            supported_exchanges=["NASDAQ", "NYSE"],
            supports_pagination=True,
            supports_incremental_discovery=False,
            is_enabled=self.settings.ALPACA_ENABLED,
        )

    async def health_check(self) -> ProviderHealthInfo:
        if not self.settings.ALPACA_ENABLED:
            return ProviderHealthInfo(
                provider_code=ALPACA_PROVIDER_CODE,
                healthy=False,
                message="Alpaca provider is disabled (ALPACA_ENABLED=false).",
            )
        if not self.client.has_credentials:
            return ProviderHealthInfo(
                provider_code=ALPACA_PROVIDER_CODE,
                healthy=False,
                message="ALPACA_API_KEY / ALPACA_API_SECRET are not configured.",
            )
        start = time.perf_counter()
        try:
            probe_sym = self.settings.ALPACA_WATCHLIST[0] if self.settings.ALPACA_WATCHLIST else "AAPL"
            await self.client.get_latest_bars(symbols=[probe_sym], feed=ALPACA_BASIC_FEED)
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return ProviderHealthInfo(
                provider_code=ALPACA_PROVIDER_CODE,
                healthy=True,
                latency_ms=latency_ms,
                message="OK (feed=iex)",
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return ProviderHealthInfo(
                provider_code=ALPACA_PROVIDER_CODE,
                healthy=False,
                latency_ms=latency_ms,
                message=str(exc),
            )

    async def discover_instruments(
        self, request: InstrumentDiscoveryRequest
    ) -> InstrumentDiscoveryPage:
        ex = request.exchange_code.strip().upper()
        if ex not in ("NASDAQ", "NYSE"):
            raise ValueError(f"AlpacaProvider supports US equities (NASDAQ/NYSE), got '{ex}'.")
        records = [
            DiscoveredInstrumentRecord(
                provider_instrument_id=sym,
                provider_symbol=sym,
                exchange_code=ex,
                market=Market.UNITED_STATES,
                asset_class=AssetClass.EQUITY,
                symbol=sym,
                trading_symbol=sym,
                currency="USD",
                status=InstrumentStatus.ACTIVE,
                metadata={"feed": ALPACA_BASIC_FEED, "entitlement_tier": "basic_iex"},
            )
            for sym in self.settings.ALPACA_WATCHLIST
        ]
        return InstrumentDiscoveryPage(records=records, has_more=False, total_available=len(records))

    async def get_instrument_metadata(
        self, request: InstrumentMetadataRequest
    ) -> DiscoveredInstrumentRecord | None:
        sym = (request.provider_symbol or request.provider_instrument_id or "").strip().upper()
        if not sym:
            return None
        return DiscoveredInstrumentRecord(
            provider_instrument_id=sym,
            provider_symbol=sym,
            exchange_code=request.exchange_code.strip().upper(),
            market=Market.UNITED_STATES,
            asset_class=AssetClass.EQUITY,
            symbol=sym,
            trading_symbol=sym,
            currency="USD",
            status=InstrumentStatus.ACTIVE,
        )

    async def fetch_historical_bars(
        self,
        *,
        symbols: list[str],
        timeframe: str,
        start: datetime | None = None,
        end: datetime | None = None,
        feed: str = ALPACA_BASIC_FEED,
    ) -> list[AlpacaBar]:
        if timeframe not in SUPPORTED_ALPACA_TIMEFRAMES:
            raise ValueError(f"Unsupported Alpaca timeframe '{timeframe}'.")
        verified_feed = assert_iex_feed(feed)
        tf_param = SUPPORTED_ALPACA_TIMEFRAMES[timeframe]

        bars: list[AlpacaBar] = []
        page_token: str | None = None
        while True:
            data = await self.client.get_bars(
                symbols=symbols,
                timeframe=tf_param,
                start=start.isoformat() if start else None,
                end=end.isoformat() if end else None,
                feed=verified_feed,
                page_token=page_token,
            )
            bars_map = data.get("bars") or {}
            for sym, raw_list in bars_map.items():
                for item in raw_list:
                    bars.append(
                        parse_alpaca_bar(item, symbol=sym, timeframe=timeframe, feed=verified_feed)
                    )
            page_token = data.get("next_page_token")
            if not page_token:
                break
        return bars

    async def fetch_latest_trades(
        self, *, symbols: list[str], feed: str = ALPACA_BASIC_FEED
    ) -> dict[str, AlpacaTrade]:
        verified_feed = assert_iex_feed(feed)
        data = await self.client.get_latest_trades(symbols=symbols, feed=verified_feed)
        return {
            sym: parse_alpaca_trade(raw, symbol=sym, feed=verified_feed)
            for sym, raw in (data.get("trades") or {}).items()
        }

    async def fetch_latest_quotes(
        self, *, symbols: list[str], feed: str = ALPACA_BASIC_FEED
    ) -> dict[str, AlpacaQuote]:
        verified_feed = assert_iex_feed(feed)
        data = await self.client.get_latest_quotes(symbols=symbols, feed=verified_feed)
        return {
            sym: parse_alpaca_quote(raw, symbol=sym, feed=verified_feed)
            for sym, raw in (data.get("quotes") or {}).items()
        }
