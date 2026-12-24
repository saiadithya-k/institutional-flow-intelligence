"""FastAPI routes for Twelve Data and Alpaca market data providers."""

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.database.session import get_db_session
from app.market_data.providers.alpaca.client import AlpacaConfigurationError
from app.market_data.providers.alpaca.constants import ALPACA_PROVIDER_CODE
from app.market_data.providers.alpaca.ingestion import AlpacaIngestionService
from app.market_data.providers.alpaca.provider import AlpacaProvider
from app.market_data.providers.registry import ProviderUnavailableError
from app.market_data.providers.twelve_data.client import TwelveDataConfigurationError
from app.market_data.providers.twelve_data.constants import TWELVE_DATA_PROVIDER_CODE
from app.market_data.providers.twelve_data.ingestion import TwelveDataIngestionService
from app.market_data.providers.twelve_data.provider import TwelveDataProvider
from app.market_data.timeseries.models import MarketCandle, MarketQuote

router = APIRouter(prefix="/market-data/providers", tags=["Equity & Multi-Asset Providers"])


class TwelveDataSyncRequest(BaseModel):
    symbols: list[str] | None = None
    exchange_code: str = Field(default="NASDAQ", min_length=1, max_length=32)
    timeframe: str = Field(default="1d")
    days: int = Field(default=30, ge=1, le=365)


class AlpacaSyncRequest(BaseModel):
    symbols: list[str] | None = None
    timeframe: str = Field(default="1d")
    days: int = Field(default=30, ge=1, le=365)
    include_quotes: bool = False


def _get_td(request: Request) -> TwelveDataProvider:
    p = getattr(request.app.state, "twelve_data_provider", None)
    if p is None:
        raise ProviderUnavailableError("Twelve Data provider is not initialized.")
    return p


def _require_td_ready(request: Request) -> TwelveDataProvider:
    settings: Settings = request.app.state.settings
    p = _get_td(request)
    if not settings.TWELVE_DATA_ENABLED:
        raise ProviderUnavailableError("Twelve Data provider is disabled (TWELVE_DATA_ENABLED=false).")
    if not p.client.has_api_key:
        raise TwelveDataConfigurationError()
    return p


def _get_alpaca(request: Request) -> AlpacaProvider:
    p = getattr(request.app.state, "alpaca_provider", None)
    if p is None:
        raise ProviderUnavailableError("Alpaca provider is not initialized.")
    return p


def _require_alpaca_ready(request: Request) -> AlpacaProvider:
    settings: Settings = request.app.state.settings
    p = _get_alpaca(request)
    if not settings.ALPACA_ENABLED:
        raise ProviderUnavailableError("Alpaca provider is disabled (ALPACA_ENABLED=false).")
    if not p.client.has_credentials:
        raise AlpacaConfigurationError()
    return p


# --- Twelve Data Routes ---


@router.get("/twelve-data/health", summary="Twelve Data provider health and entitlement")
async def twelve_data_health(request: Request) -> dict[str, Any]:
    p = _get_td(request)
    h = await p.health_check()
    return {
        **h.model_dump(),
        "enabled": request.app.state.settings.TWELVE_DATA_ENABLED,
        "entitlement": p.entitlement.model_dump(),
    }


@router.get("/twelve-data/usage", summary="Twelve Data credit usage telemetry")
async def twelve_data_usage(
    request: Request,
    refresh: bool = Query(default=False),
) -> dict[str, Any]:
    p = _get_td(request)
    if refresh:
        _require_td_ready(request)
        await p.client.get_api_usage()
    return p.client.usage.model_dump()


@router.get("/twelve-data/symbols", summary="Search Twelve Data symbols")
async def twelve_data_symbols(
    request: Request,
    q: str = Query(..., min_length=1, max_length=64),
    limit: int = Query(default=20, ge=1, le=50),
) -> dict[str, Any]:
    p = _require_td_ready(request)
    return await p.client.symbol_search(symbol=q, outputsize=limit)


@router.get("/twelve-data/ingestion", summary="Twelve Data ingestion and WebSocket status")
async def twelve_data_ingestion_status(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ws = getattr(request.app.state, "twelve_data_ws_manager", None)
    candle_count = int(
        (
            await session.execute(
                select(func.count())
                .select_from(MarketCandle)
                .where(MarketCandle.provider_code == TWELVE_DATA_PROVIDER_CODE)
            )
        ).scalar_one()
    )
    return {
        "provider_code": TWELVE_DATA_PROVIDER_CODE,
        "enabled": request.app.state.settings.TWELVE_DATA_ENABLED,
        "watchlist": request.app.state.settings.TWELVE_DATA_WATCHLIST,
        "stored_candles": candle_count,
        "websocket": ws.status() if ws else {"running": False, "connected": False},
    }


@router.post("/twelve-data/sync", summary="Synchronize historical Twelve Data bars")
async def twelve_data_sync(
    payload: TwelveDataSyncRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    p = _require_td_ready(request)
    svc = TwelveDataIngestionService(
        session=session,
        provider=p,
        settings=request.app.state.settings,
        redis_client=getattr(request.app.state, "redis_client", None),
        policy_service=getattr(request.app.state, "data_access_policy_service", None),
    )
    return await svc.sync_historical_bars(
        symbols=payload.symbols,
        exchange_code=payload.exchange_code,
        timeframe=payload.timeframe,
        days=payload.days,
    )


# --- Alpaca Routes ---


@router.get("/alpaca/health", summary="Alpaca Market Data provider health and IEX entitlement")
async def alpaca_health(request: Request) -> dict[str, Any]:
    p = _get_alpaca(request)
    h = await p.health_check()
    return {
        **h.model_dump(),
        "enabled": request.app.state.settings.ALPACA_ENABLED,
        "entitlement": p.entitlement.model_dump(),
    }


@router.get("/alpaca/usage", summary="Alpaca historical request usage telemetry")
async def alpaca_usage(request: Request) -> dict[str, Any]:
    p = _get_alpaca(request)
    return {
        "provider_code": ALPACA_PROVIDER_CODE,
        "feed": p.entitlement.permitted_feed,
        "usage": p.client.usage.model_dump(),
    }


@router.get("/alpaca/subscriptions", summary="Alpaca IEX WebSocket subscription status")
async def alpaca_subscriptions(request: Request) -> dict[str, Any]:
    ws = getattr(request.app.state, "alpaca_ws_manager", None)
    return ws.status() if ws else {"running": False, "connected": False, "feed": "iex"}


@router.get("/alpaca/ingestion", summary="Alpaca ingestion and stored candle/quote counts")
async def alpaca_ingestion_status(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ws = getattr(request.app.state, "alpaca_ws_manager", None)
    candle_count = int(
        (
            await session.execute(
                select(func.count())
                .select_from(MarketCandle)
                .where(MarketCandle.provider_code == ALPACA_PROVIDER_CODE)
            )
        ).scalar_one()
    )
    quote_count = int(
        (
            await session.execute(
                select(func.count())
                .select_from(MarketQuote)
                .where(MarketQuote.provider_code == ALPACA_PROVIDER_CODE)
            )
        ).scalar_one()
    )
    return {
        "provider_code": ALPACA_PROVIDER_CODE,
        "enabled": request.app.state.settings.ALPACA_ENABLED,
        "feed": request.app.state.settings.ALPACA_FEED,
        "watchlist": request.app.state.settings.ALPACA_WATCHLIST,
        "stored_candles": candle_count,
        "stored_quotes": quote_count,
        "websocket": ws.status() if ws else {"running": False, "connected": False},
    }


@router.post("/alpaca/sync", summary="Synchronize historical Alpaca IEX bars and optional quotes")
async def alpaca_sync(
    payload: AlpacaSyncRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    p = _require_alpaca_ready(request)
    svc = AlpacaIngestionService(
        session=session,
        provider=p,
        settings=request.app.state.settings,
        redis_client=getattr(request.app.state, "redis_client", None),
        policy_service=getattr(request.app.state, "data_access_policy_service", None),
    )
    bars_res = await svc.sync_historical_bars(
        symbols=payload.symbols,
        timeframe=payload.timeframe,
        days=payload.days,
    )
    if payload.include_quotes:
        bars_res["quotes_sync"] = await svc.sync_latest_quotes(symbols=payload.symbols)
    return bars_res
