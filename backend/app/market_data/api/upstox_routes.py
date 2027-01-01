"""Owner-only API routes for Upstox Personal Research integration (read-only market data)."""

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import IFIException
from app.database.session import get_db_session
from app.security.dependencies import get_current_user, require_owner
from app.security.schemas import AuthenticatedPrincipal
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import enforce_shared_pipeline_access
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.personal.models import (
    PersonalDepthSnapshot,
    PersonalMarketCandle,
    PersonalMarketQuote,
)
from app.market_data.providers.upstox.constants import (
    UPSTOX_PROVIDER_CODE,
    UPSTOX_SUPPORTED_EXCHANGES,
)
from app.market_data.providers.upstox.provider import UpstoxProvider

router = APIRouter(prefix="/upstox", tags=["Upstox Personal Research"])

_ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _require_owner_local_access(request: Request, principal: AuthenticatedPrincipal) -> UpstoxProvider:
    """Only the owner, or a local caller while login is off.

    In Docker every request arrives from the network gateway, so the address cannot prove who is
    calling. With login on, the owner's login does.
    """
    settings = request.app.state.settings
    if settings.UPSTOX_ACCESS_MODE != "personal":
        raise IFIException(
            message="Upstox endpoints are restricted to single-user personal mode.",
            status_code=403,
            error_code="upstox_personal_mode_required",
        )
    client_host = request.client.host if request.client else ""
    owner_login = bool(settings.AUTH_ENABLED) and principal.is_super_admin
    if client_host not in _ALLOWED_LOCAL_HOSTS and not owner_login:
        raise IFIException(
            message="Upstox personal research endpoints are restricted to local owner access.",
            status_code=403,
            error_code="upstox_owner_only",
        )
    provider = getattr(request.app.state, "upstox_provider", None)
    if provider is None:
        raise IFIException(
            message="Upstox provider is not initialized.",
            status_code=503,
            error_code="upstox_unavailable",
        )
    return provider


@router.get("/status", summary="Upstox personal provider status (no secrets)")
async def upstox_status(request: Request, principal: AuthenticatedPrincipal = Depends(get_current_user)) -> dict[str, Any]:
    provider = _require_owner_local_access(request, principal)
    ws = getattr(request.app.state, "upstox_ws_manager", None)
    policy = getattr(request.app.state, "data_access_policy_service", None)
    entitlement_status = policy.get_provider_access_status(UPSTOX_PROVIDER_CODE) if policy else None
    return {
        "provider_code": UPSTOX_PROVIDER_CODE,
        "enabled": request.app.state.settings.UPSTOX_ENABLED,
        "access_mode": request.app.state.settings.UPSTOX_ACCESS_MODE,
        "feed_version": request.app.state.settings.UPSTOX_MARKET_FEED_VERSION,
        "has_token": provider.client.has_token,
        "entitlement": entitlement_status.model_dump() if entitlement_status else None,
        "websocket": ws.status() if ws else {"running": False, "connected": False},
    }


@router.get("/health", summary="Upstox personal provider health")
async def upstox_health(request: Request, principal: AuthenticatedPrincipal = Depends(get_current_user)) -> dict[str, Any]:
    provider = _require_owner_local_access(request, principal)
    info = await provider.health_check()
    return info.model_dump()


@router.get("/capabilities", summary="Upstox personal provider capabilities")
async def upstox_capabilities(request: Request, principal: AuthenticatedPrincipal = Depends(get_current_user)) -> dict[str, Any]:
    provider = _require_owner_local_access(request, principal)
    return provider.capabilities().model_dump()


@router.post("/connect", summary="Owner-only connect to Upstox Market Feed V3", dependencies=[Depends(require_owner)])
async def upstox_connect(request: Request, principal: AuthenticatedPrincipal = Depends(get_current_user)) -> dict[str, Any]:
    _require_owner_local_access(request, principal)
    settings = request.app.state.settings
    if not settings.UPSTOX_ENABLED or not settings.UPSTOX_CONNECTION_ENABLED:
        raise IFIException(
            message="Upstox connection is disabled in configuration.",
            status_code=403,
            error_code="upstox_connection_disabled",
        )
    policy = getattr(request.app.state, "data_access_policy_service", None)
    enforce_shared_pipeline_access(
        policy,
        UPSTOX_PROVIDER_CODE,
        purposes=[DataPurpose.INGESTION],
        target_scope=DataAccessScope.PERSONAL,
        target_is_shared_pipeline=False,
    )
    ws = getattr(request.app.state, "upstox_ws_manager", None)
    if ws is None:
        raise IFIException(
            message="Upstox WebSocket manager is not initialized.",
            status_code=503,
            error_code="upstox_ws_unavailable",
        )
    await ws.start()
    return {"status": "connecting", "websocket": ws.status()}


@router.post("/disconnect", summary="Owner-only disconnect from Upstox Market Feed V3", dependencies=[Depends(require_owner)])
async def upstox_disconnect(request: Request, principal: AuthenticatedPrincipal = Depends(get_current_user)) -> dict[str, Any]:
    _require_owner_local_access(request, principal)
    ws = getattr(request.app.state, "upstox_ws_manager", None)
    if ws is not None:
        await ws.stop()
    return {"status": "disconnected", "websocket": ws.status() if ws else {"running": False, "connected": False}}


@router.get("/instruments", summary="List NSE/BSE instruments mapped for Upstox", dependencies=[Depends(require_owner)])
async def upstox_instruments(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    _require_owner_local_access(request, principal)
    policy = getattr(request.app.state, "data_access_policy_service", None)
    enforce_shared_pipeline_access(
        policy,
        UPSTOX_PROVIDER_CODE,
        purposes=[DataPurpose.ANALYTICS],
        target_scope=DataAccessScope.PERSONAL,
        target_is_shared_pipeline=False,
    )
    stmt = (
        select(Instrument)
        .join(Instrument.exchange)
        .where(Exchange.exchange_code.in_(list(UPSTOX_SUPPORTED_EXCHANGES)))
        .limit(200)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    return {
        "items": [
            {
                "id": r.id,
                "symbol": r.symbol,
                "name": r.name,
                "exchange_instrument_id": r.exchange_instrument_id,
                "isin": r.isin,
            }
            for r in rows
        ],
        "total": len(rows),
    }


@router.get("/market-data/status", summary="Upstox personal database storage counts", dependencies=[Depends(require_owner)])
async def upstox_market_data_status(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    _require_owner_local_access(request, principal)
    candles = int((await session.execute(select(func.count()).select_from(PersonalMarketCandle))).scalar_one())
    quotes = int((await session.execute(select(func.count()).select_from(PersonalMarketQuote))).scalar_one())
    depths = int((await session.execute(select(func.count()).select_from(PersonalDepthSnapshot))).scalar_one())
    return {
        "provider_code": UPSTOX_PROVIDER_CODE,
        "data_classification": "PERSONAL_RESTRICTED",
        "personal_candles": candles,
        "personal_quotes": quotes,
        "personal_depth_snapshots": depths,
    }
