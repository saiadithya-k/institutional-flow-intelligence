"""BinanceSpotProvider implementing the M2.1 MarketDataProvider interface."""

from datetime import datetime, timezone
from decimal import Decimal
import time
from typing import Any

from app.core.config import Settings
from app.market_data.domain.enums import AssetClass, InstrumentStatus, Market
from app.market_data.providers.base import MarketDataProvider
from app.market_data.providers.binance.client import BinanceRestClient
from app.market_data.providers.binance.constants import (
    BINANCE_EXCHANGE_CODE,
    BINANCE_PROVIDER_CODE,
    SUPPORTED_KLINE_INTERVALS,
)
from app.market_data.providers.binance.schemas import (
    BinanceBookTicker,
    BinanceDiscoveryFilterMode,
    BinanceKline,
    BinanceOrderBookSnapshot,
    BinanceSymbolSummary,
    BinanceTrade,
)
from app.market_data.providers.binance.validators import (
    parse_and_validate_agg_trade,
    parse_and_validate_kline,
    parse_and_validate_raw_trade,
    parse_book_ticker,
    parse_order_book_snapshot,
)
from app.market_data.providers.contracts import (
    DiscoveredInstrumentRecord,
    InstrumentDiscoveryPage,
    InstrumentDiscoveryRequest,
    InstrumentMetadataRequest,
    ProviderCapability,
    ProviderHealthInfo,
)


def _map_binance_status(raw_status: str) -> InstrumentStatus:
    upper = raw_status.strip().upper()
    if upper == "TRADING":
        return InstrumentStatus.ACTIVE
    if upper in ("BREAK", "HALT", "AUCTION_MATCH"):
        return InstrumentStatus.SUSPENDED
    if upper in ("END_OF_DAY", "POST_TRADING", "PRE_TRADING"):
        return InstrumentStatus.INACTIVE
    return InstrumentStatus.UNKNOWN


def _is_spot_eligible(symbol_info: dict[str, Any]) -> bool:
    """Include only Spot instruments; exclude Futures/perpetuals/leveraged-only."""
    if symbol_info.get("isSpotTradingAllowed") is True:
        return True
    perms = set(symbol_info.get("permissions") or [])
    if "SPOT" in perms:
        return True
    for pset in symbol_info.get("permissionSets") or []:
        if "SPOT" in pset:
            return True
    return False


def _extract_filters(symbol_info: dict[str, Any]) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    tick_size: Decimal | None = None
    step_size: Decimal | None = None
    min_qty: Decimal | None = None
    for f in symbol_info.get("filters") or []:
        ftype = f.get("filterType")
        if ftype == "PRICE_FILTER" and f.get("tickSize") is not None:
            tick_size = Decimal(str(f["tickSize"]))
        elif ftype == "LOT_SIZE":
            if f.get("stepSize") is not None:
                step_size = Decimal(str(f["stepSize"]))
            if f.get("minQty") is not None:
                min_qty = Decimal(str(f["minQty"]))
    return tick_size, step_size, min_qty


class BinanceSpotProvider(MarketDataProvider):
    """Public market-data provider for Binance Spot (data-api.binance.vision)."""

    def __init__(
        self,
        settings: Settings,
        rest_client: BinanceRestClient | None = None,
        filter_mode: BinanceDiscoveryFilterMode = BinanceDiscoveryFilterMode.ALLOWLIST,
        quote_assets: list[str] | None = None,
        allowlist: list[str] | None = None,
    ) -> None:
        self.settings = settings
        self.rest_client = rest_client or BinanceRestClient(
            base_url=settings.BINANCE_REST_BASE_URL,
            timeout_seconds=settings.BINANCE_REQUEST_TIMEOUT_SECONDS,
            max_retries=settings.BINANCE_RECONNECT_MAX_RETRIES,
        )
        self.filter_mode = filter_mode
        self.quote_assets = [q.strip().upper() for q in (quote_assets or ["USDT"])]
        self.allowlist = [
            s.strip().upper()
            for s in (allowlist if allowlist is not None else settings.BINANCE_INITIAL_SYMBOLS)
        ]

    @property
    def provider_code(self) -> str:
        return BINANCE_PROVIDER_CODE

    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_code=BINANCE_PROVIDER_CODE,
            provider_name="Binance Spot Public Market Data",
            version="1.0.0",
            supported_markets=[Market.CRYPTO],
            supported_exchanges=[BINANCE_EXCHANGE_CODE],
            supports_pagination=True,
            supports_incremental_discovery=False,
            is_enabled=self.settings.BINANCE_ENABLED,
        )

    async def health_check(self) -> ProviderHealthInfo:
        start = time.perf_counter()
        try:
            await self.rest_client.ping()
            server_time = await self.rest_client.get_server_time()
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return ProviderHealthInfo(
                provider_code=BINANCE_PROVIDER_CODE,
                healthy=True,
                latency_ms=latency_ms,
                message=f"OK (serverTime={server_time})",
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return ProviderHealthInfo(
                provider_code=BINANCE_PROVIDER_CODE,
                healthy=False,
                latency_ms=latency_ms,
                message=str(exc),
            )

    async def get_exchange_info(
        self, symbols: list[str] | None = None
    ) -> dict[str, Any]:
        """Fetch raw Binance /api/v3/exchangeInfo payload."""
        return await self.rest_client.get_exchange_info(symbols=symbols)

    async def get_spot_symbols(
        self,
        *,
        filter_mode: BinanceDiscoveryFilterMode | None = None,
        allowlist: list[str] | None = None,
        quote_assets: list[str] | None = None,
    ) -> list[BinanceSymbolSummary]:
        """Return eligible Spot symbol summaries filtered by configured mode."""
        mode = filter_mode or self.filter_mode
        active_allowlist = [s.upper() for s in (allowlist if allowlist is not None else self.allowlist)]
        active_quotes = {q.upper() for q in (quote_assets if quote_assets is not None else self.quote_assets)}

        # When filtering by explicit allowlist, request only those symbols if non-empty
        info = await self.get_exchange_info(
            symbols=active_allowlist if mode == BinanceDiscoveryFilterMode.ALLOWLIST and active_allowlist else None
        )

        summaries: list[BinanceSymbolSummary] = []
        for raw_sym in info.get("symbols") or []:
            if not _is_spot_eligible(raw_sym):
                continue
            sym = str(raw_sym["symbol"]).upper()
            quote = str(raw_sym["quoteAsset"]).upper()

            if mode == BinanceDiscoveryFilterMode.ALLOWLIST and active_allowlist and sym not in active_allowlist:
                continue
            if mode == BinanceDiscoveryFilterMode.QUOTE_ASSETS and quote not in active_quotes:
                continue

            tick_size, step_size, min_qty = _extract_filters(raw_sym)
            perms = list(raw_sym.get("permissions") or [])
            if not perms:
                for pset in raw_sym.get("permissionSets") or []:
                    perms.extend(pset)

            summaries.append(
                BinanceSymbolSummary(
                    symbol=sym,
                    status=str(raw_sym.get("status", "UNKNOWN")),
                    base_asset=str(raw_sym["baseAsset"]).upper(),
                    quote_asset=quote,
                    is_spot_trading_allowed=bool(raw_sym.get("isSpotTradingAllowed", False)),
                    tick_size=tick_size,
                    step_size=step_size,
                    min_qty=min_qty,
                    permissions=sorted(set(perms)),
                )
            )
        return summaries

    async def discover_instruments(
        self, request: InstrumentDiscoveryRequest
    ) -> InstrumentDiscoveryPage:
        """Discover Binance Spot instruments into M2.1 DiscoveredInstrumentRecord format."""
        if request.exchange_code.strip().upper() != BINANCE_EXCHANGE_CODE:
            raise ValueError(
                f"BinanceSpotProvider only supports exchange '{BINANCE_EXCHANGE_CODE}'."
            )

        info = await self.get_exchange_info(
            symbols=self.allowlist
            if self.filter_mode == BinanceDiscoveryFilterMode.ALLOWLIST and self.allowlist
            else None
        )
        server_time_ms = info.get("serverTime")
        provider_ts = (
            datetime.fromtimestamp(int(server_time_ms) / 1000.0, tz=timezone.utc)
            if server_time_ms
            else datetime.now(timezone.utc)
        )

        records: list[DiscoveredInstrumentRecord] = []
        for raw_sym in info.get("symbols") or []:
            if not _is_spot_eligible(raw_sym):
                continue
            sym = str(raw_sym["symbol"]).upper()
            quote = str(raw_sym["quoteAsset"]).upper()
            if (
                self.filter_mode == BinanceDiscoveryFilterMode.ALLOWLIST
                and self.allowlist
                and sym not in self.allowlist
            ):
                continue
            if (
                self.filter_mode == BinanceDiscoveryFilterMode.QUOTE_ASSETS
                and quote not in self.quote_assets
            ):
                continue

            tick_size, step_size, min_qty = _extract_filters(raw_sym)
            base_asset = str(raw_sym["baseAsset"]).upper()
            records.append(
                DiscoveredInstrumentRecord(
                    provider_instrument_id=sym,
                    provider_symbol=sym,
                    exchange_code=BINANCE_EXCHANGE_CODE,
                    market=Market.CRYPTO,
                    asset_class=AssetClass.CRYPTO_SPOT,
                    symbol=sym,
                    trading_symbol=f"{base_asset}/{quote}",
                    name=f"{base_asset} / {quote} Spot",
                    exchange_instrument_id=sym,
                    base_asset=base_asset,
                    quote_asset=quote,
                    currency=quote,
                    lot_size=step_size,
                    tick_size=tick_size,
                    status=_map_binance_status(str(raw_sym.get("status", "UNKNOWN"))),
                    provider_timestamp=provider_ts,
                    metadata={
                        "min_qty": str(min_qty) if min_qty is not None else None,
                        "is_spot_trading_allowed": raw_sym.get("isSpotTradingAllowed"),
                        "raw_status": raw_sym.get("status"),
                    },
                )
            )

        offset = int(request.cursor) if request.cursor else 0
        end = offset + request.page_size
        page_records = records[offset:end]
        has_more = end < len(records)
        return InstrumentDiscoveryPage(
            records=page_records,
            next_cursor=str(end) if has_more else None,
            has_more=has_more,
            total_available=len(records),
        )

    async def get_instrument_metadata(
        self, request: InstrumentMetadataRequest
    ) -> DiscoveredInstrumentRecord | None:
        if request.exchange_code.strip().upper() != BINANCE_EXCHANGE_CODE:
            return None
        target = (request.provider_symbol or request.provider_instrument_id or "").strip().upper()
        if not target:
            return None
        page = await self.discover_instruments(
            InstrumentDiscoveryRequest(exchange_code=BINANCE_EXCHANGE_CODE, page_size=5000)
        )
        for rec in page.records:
            if rec.symbol == target or rec.provider_instrument_id == target:
                return rec
        return None

    async def fetch_klines(
        self,
        *,
        symbol: str,
        interval: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 1000,
    ) -> list[BinanceKline]:
        """Fetch and validate historical klines for a symbol and supported interval."""
        if interval not in SUPPORTED_KLINE_INTERVALS:
            raise ValueError(
                f"Unsupported Binance interval '{interval}'. Allowed: {SUPPORTED_KLINE_INTERVALS}"
            )
        raw_klines = await self.rest_client.get_klines(
            symbol=symbol,
            interval=interval,
            start_time_ms=int(start_time.timestamp() * 1000) if start_time else None,
            end_time_ms=int(end_time.timestamp() * 1000) if end_time else None,
            limit=limit,
        )
        return [
            parse_and_validate_kline(item, symbol=symbol, timeframe=interval)
            for item in raw_klines
        ]

    async def fetch_recent_trades(
        self, *, symbol: str, limit: int = 500
    ) -> list[BinanceTrade]:
        """Fetch and validate recent raw trades (/api/v3/trades)."""
        raw = await self.rest_client.get_trades(symbol=symbol, limit=limit)
        return [parse_and_validate_raw_trade(item, symbol=symbol) for item in raw]

    async def fetch_agg_trades(
        self,
        *,
        symbol: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        from_id: int | None = None,
        limit: int = 500,
    ) -> list[BinanceTrade]:
        """Fetch and validate historical/aggregate trades (/api/v3/aggTrades)."""
        raw = await self.rest_client.get_agg_trades(
            symbol=symbol,
            start_time_ms=int(start_time.timestamp() * 1000) if start_time else None,
            end_time_ms=int(end_time.timestamp() * 1000) if end_time else None,
            from_id=from_id,
            limit=limit,
        )
        return [parse_and_validate_agg_trade(item, symbol=symbol) for item in raw]

    async def fetch_book_ticker(self, *, symbol: str) -> BinanceBookTicker:
        """Fetch best bid/ask (/api/v3/ticker/bookTicker)."""
        raw = await self.rest_client.get_book_ticker(symbol=symbol)
        return parse_book_ticker(raw)

    async def fetch_order_book(
        self, *, symbol: str, limit: int = 100
    ) -> BinanceOrderBookSnapshot:
        """Fetch REST depth snapshot (/api/v3/depth)."""
        raw = await self.rest_client.get_depth(symbol=symbol, limit=limit)
        return parse_order_book_snapshot(raw, symbol=symbol)

