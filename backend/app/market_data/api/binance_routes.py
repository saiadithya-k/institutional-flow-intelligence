"""FastAPI routes for Binance Spot market data, discovery, ingestion, and queries."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.database.session import get_db_session
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import enforce_shared_pipeline_access
from app.market_data.instruments.discovery import InstrumentDiscoveryService
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.instruments.schemas import DiscoveryRunResponse
from app.market_data.providers.binance.constants import (
    BINANCE_EXCHANGE_CODE,
    BINANCE_PROVIDER_CODE,
    SUPPORTED_KLINE_INTERVALS,
)
from app.market_data.providers.binance.events import BinanceEventPublisher
from app.market_data.providers.binance.ingestion import BinanceIngestionService
from app.market_data.providers.binance.provider import BinanceSpotProvider
from app.market_data.providers.binance.schemas import (
    BinanceBookTicker,
    BinanceDiscoveryFilterMode,
    BinanceOrderBookSnapshot,
    BinanceRateLimitState,
    BinanceSymbolSummary,
)
from app.market_data.providers.registry import ProviderUnavailableError
from app.market_data.timeseries.models import MarketCandle, MarketTrade
from app.security.dependencies import get_current_user
from app.security.schemas import AuthenticatedPrincipal

router = APIRouter(prefix="/market-data", tags=["Binance Market Data"])


def _require_display(request: Request, principal: AuthenticatedPrincipal) -> None:
    """Binance data is for the owner's personal use, so other users need team display permission."""
    enforce_shared_pipeline_access(
        getattr(request.app.state, "data_access_policy_service", None),
        BINANCE_PROVIDER_CODE,
        purposes=[DataPurpose.DASHBOARD_DISPLAY],
        target_scope=DataAccessScope.PERSONAL if principal.is_super_admin else DataAccessScope.TEAM,
        target_is_shared_pipeline=not principal.is_super_admin,
    )


class BinanceHealthResponse(BaseModel):
    """Health and rate-limit status for the Binance Spot provider."""

    provider_code: str
    enabled: bool
    healthy: bool
    latency_ms: float | None = None
    message: str
    rate_limits: BinanceRateLimitState


class BinanceDiscoveryRequest(BaseModel):
    """Request to run Binance Spot instrument discovery."""

    filter_mode: BinanceDiscoveryFilterMode = BinanceDiscoveryFilterMode.ALLOWLIST
    symbols: list[str] | None = None
    quote_assets: list[str] | None = None
    page_size: int | None = Field(default=None, ge=1, le=5000)


class BinanceHistoricalSyncRequest(BaseModel):
    """Request to synchronize historical Binance Spot klines."""

    symbols: list[str] | None = None
    timeframes: list[str] | None = None
    days: int | None = Field(default=None, ge=1, le=365)
    incremental: bool = True


class MarketCandleResponse(BaseModel):
    """Persisted OHLCV candle response."""

    instrument_id: int
    timeframe: str
    open_time: datetime
    close_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    base_volume: Decimal
    quote_volume: Decimal
    trade_count: int
    taker_buy_base_volume: Decimal | None = None
    taker_buy_quote_volume: Decimal | None = None
    provider_code: str
    exchange_code: str
    original_symbol: str
    source_type: str
    validation_status: str
    ingestion_timestamp: datetime


class CandleListResponse(BaseModel):
    """Paginated candle list response."""

    items: list[MarketCandleResponse]
    total: int
    page: int
    page_size: int


class MarketTradeResponse(BaseModel):
    """Persisted trade response."""

    instrument_id: int
    trade_kind: str
    exchange_trade_id: int
    exchange_timestamp: datetime
    trade_price: Decimal
    trade_quantity: Decimal
    quote_quantity: Decimal | None = None
    is_buyer_maker: bool
    provider_code: str
    exchange_code: str
    original_symbol: str
    source_type: str
    validation_status: str
    ingestion_timestamp: datetime


class TradeListResponse(BaseModel):
    """Paginated trade list response."""

    items: list[MarketTradeResponse]
    total: int
    page: int
    page_size: int


class OrderBookCombinedResponse(BaseModel):
    """Order-book snapshot and best bid/ask ticker."""

    book_ticker: BinanceBookTicker
    depth_snapshot: BinanceOrderBookSnapshot | None = None


def _get_binance_provider(request: Request) -> BinanceSpotProvider:
    provider = getattr(request.app.state, "binance_provider", None)
    if provider is None:
        raise ProviderUnavailableError("Binance Spot provider is not initialized.")
    return provider


def _require_binance_enabled(request: Request) -> BinanceSpotProvider:
    settings: Settings = request.app.state.settings
    provider = _get_binance_provider(request)
    if not settings.BINANCE_ENABLED:
        raise ProviderUnavailableError(
            "Binance Spot provider is disabled (BINANCE_ENABLED=false).",
            details={"provider_code": BINANCE_PROVIDER_CODE},
        )
    return provider


@router.get(
    "/providers/binance/health",
    response_model=BinanceHealthResponse,
    summary="Binance Spot provider health and rate-limit status",
)
async def binance_health(request: Request) -> BinanceHealthResponse:
    settings: Settings = request.app.state.settings
    provider = _get_binance_provider(request)
    if not settings.BINANCE_ENABLED:
        return BinanceHealthResponse(
            provider_code=BINANCE_PROVIDER_CODE,
            enabled=False,
            healthy=False,
            message="Binance Spot provider is disabled (BINANCE_ENABLED=false).",
            rate_limits=provider.rest_client.rate_limit_state,
        )
    info = await provider.health_check()
    return BinanceHealthResponse(
        provider_code=BINANCE_PROVIDER_CODE,
        enabled=True,
        healthy=info.healthy,
        latency_ms=info.latency_ms,
        message=info.message,
        rate_limits=provider.rest_client.rate_limit_state,
    )


@router.get(
    "/providers/binance/exchange-info",
    summary="Retrieve Binance Spot /api/v3/exchangeInfo metadata",
)
async def binance_exchange_info(
    request: Request,
    symbols: str | None = Query(default=None, description="Comma-separated symbols"),
) -> dict[str, Any]:
    provider = _require_binance_enabled(request)
    sym_list = (
        [s.strip().upper() for s in symbols.split(",") if s.strip()]
        if symbols
        else None
    )
    info = await provider.get_exchange_info(symbols=sym_list)
    return {
        "timezone": info.get("timezone"),
        "serverTime": info.get("serverTime"),
        "rateLimits": info.get("rateLimits", []),
        "symbolCount": len(info.get("symbols") or []),
    }


@router.get(
    "/providers/binance/symbols",
    response_model=list[BinanceSymbolSummary],
    summary="List eligible Binance Spot symbols",
)
async def binance_symbols(
    request: Request,
    filter_mode: BinanceDiscoveryFilterMode = Query(
        default=BinanceDiscoveryFilterMode.ALLOWLIST
    ),
    symbols: str | None = Query(default=None),
    quote_assets: str | None = Query(default=None),
) -> list[BinanceSymbolSummary]:
    provider = _require_binance_enabled(request)
    sym_list = (
        [s.strip().upper() for s in symbols.split(",") if s.strip()]
        if symbols
        else None
    )
    quote_list = (
        [q.strip().upper() for q in quote_assets.split(",") if q.strip()]
        if quote_assets
        else None
    )
    return await provider.get_spot_symbols(
        filter_mode=filter_mode,
        allowlist=sym_list,
        quote_assets=quote_list,
    )


@router.post(
    "/providers/binance/discovery",
    response_model=DiscoveryRunResponse,
    summary="Run Binance Spot instrument discovery into Instrument Master",
)
async def binance_discovery(
    payload: BinanceDiscoveryRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> DiscoveryRunResponse:
    provider = _require_binance_enabled(request)
    provider.filter_mode = payload.filter_mode
    if payload.symbols is not None:
        provider.allowlist = [s.strip().upper() for s in payload.symbols if s.strip()]
    if payload.quote_assets is not None:
        provider.quote_assets = [q.strip().upper() for q in payload.quote_assets if q.strip()]

    service = InstrumentDiscoveryService(
        session=session,
        settings=request.app.state.settings,
        provider_registry=request.app.state.provider_registry,
    )
    run = await service.run_discovery(
        provider_code=BINANCE_PROVIDER_CODE,
        exchange_code=BINANCE_EXCHANGE_CODE,
        page_size=payload.page_size,
    )
    return DiscoveryRunResponse.model_validate(run)


@router.post(
    "/providers/binance/historical-sync",
    summary="Synchronize historical Binance Spot OHLCV candles into TimescaleDB",
)
async def binance_historical_sync(
    payload: BinanceHistoricalSyncRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    provider = _require_binance_enabled(request)
    redis_client = getattr(request.app.state, "redis_client", None)
    policy_service = getattr(request.app.state, "data_access_policy_service", None)
    publisher = (
        BinanceEventPublisher(redis_client, policy_service=policy_service)
        if redis_client is not None
        else None
    )
    ingestion = BinanceIngestionService(
        session=session,
        provider=provider,
        settings=request.app.state.settings,
        event_publisher=publisher,
        policy_service=policy_service,
    )
    return await ingestion.sync_historical_candles(
        symbols=payload.symbols,
        timeframes=payload.timeframes,
        days=payload.days,
        incremental=payload.incremental,
    )


@router.get(
    "/candles",
    response_model=CandleListResponse,
    summary="Query persisted OHLCV candles from TimescaleDB",
)
async def list_candles(
    request: Request,
    symbol: str = Query(..., min_length=1, max_length=64),
    timeframe: str = Query(default="1h"),
    exchange: str = Query(default=BINANCE_EXCHANGE_CODE),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=1000),
    session: AsyncSession = Depends(get_db_session),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
) -> CandleListResponse:
    _require_display(request, principal)
    if timeframe not in SUPPORTED_KLINE_INTERVALS:
        raise ProviderUnavailableError(
            f"Unsupported timeframe '{timeframe}'. Allowed: {SUPPORTED_KLINE_INTERVALS}"
        )
    stmt = (
        select(MarketCandle)
        .join(Instrument, MarketCandle.instrument_id == Instrument.id)
        .join(Exchange, Instrument.exchange_id == Exchange.id)
        .where(
            Exchange.exchange_code == exchange.strip().upper(),
            Instrument.symbol == symbol.strip().upper(),
            MarketCandle.timeframe == timeframe,
        )
    )
    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    offset = (page - 1) * page_size
    rows = list(
        (
            await session.execute(
                stmt.order_by(desc(MarketCandle.open_time)).offset(offset).limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return CandleListResponse(
        items=[MarketCandleResponse.model_validate(r, from_attributes=True) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/trades",
    response_model=TradeListResponse,
    summary="Query persisted raw or aggregate trades from TimescaleDB",
)
async def list_trades(
    request: Request,
    symbol: str = Query(..., min_length=1, max_length=64),
    trade_kind: str | None = Query(default=None, pattern="^(RAW|AGGREGATE)$"),
    exchange: str = Query(default=BINANCE_EXCHANGE_CODE),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=1000),
    session: AsyncSession = Depends(get_db_session),
    principal: AuthenticatedPrincipal = Depends(get_current_user),
) -> TradeListResponse:
    _require_display(request, principal)
    stmt = (
        select(MarketTrade)
        .join(Instrument, MarketTrade.instrument_id == Instrument.id)
        .join(Exchange, Instrument.exchange_id == Exchange.id)
        .where(
            Exchange.exchange_code == exchange.strip().upper(),
            Instrument.symbol == symbol.strip().upper(),
        )
    )
    if trade_kind:
        stmt = stmt.where(MarketTrade.trade_kind == trade_kind)

    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    offset = (page - 1) * page_size
    rows = list(
        (
            await session.execute(
                stmt.order_by(desc(MarketTrade.exchange_timestamp))
                .offset(offset)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return TradeListResponse(
        items=[MarketTradeResponse.model_validate(r, from_attributes=True) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/order-book",
    response_model=OrderBookCombinedResponse,
    summary="Fetch Binance Spot best bid/ask and optional REST depth snapshot",
)
async def get_order_book(
    request: Request,
    symbol: str = Query(..., min_length=1, max_length=64),
    include_depth: bool = Query(default=False),
    depth_limit: int = Query(default=20, ge=5, le=100),
) -> OrderBookCombinedResponse:
    provider = _require_binance_enabled(request)
    ticker = await provider.fetch_book_ticker(symbol=symbol)
    depth = (
        await provider.fetch_order_book(symbol=symbol, limit=depth_limit)
        if include_depth
        else None
    )
    return OrderBookCombinedResponse(book_ticker=ticker, depth_snapshot=depth)


@router.get(
    "/ingestion/status",
    summary="Report Binance Spot ingestion, WebSocket, and storage status",
)
async def ingestion_status(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    provider = _get_binance_provider(request)
    ws_manager = getattr(request.app.state, "binance_ws_manager", None)

    candle_count = int(
        (await session.execute(select(func.count()).select_from(MarketCandle))).scalar_one()
    )
    trade_count = int(
        (await session.execute(select(func.count()).select_from(MarketTrade))).scalar_one()
    )

    return {
        "provider_code": BINANCE_PROVIDER_CODE,
        "enabled": settings.BINANCE_ENABLED,
        "initial_symbols": settings.BINANCE_INITIAL_SYMBOLS,
        "initial_timeframes": settings.BINANCE_INITIAL_TIMEFRAMES,
        "historical_days_default": settings.BINANCE_HISTORICAL_DAYS,
        "rate_limits": provider.rest_client.rate_limit_state.model_dump(),
        "websocket": ws_manager.status() if ws_manager else {"running": False, "connected": False},
        "stored_candles_total": candle_count,
        "stored_trades_total": trade_count,
    }

