"""FastAPI routes for M3.7 Backtesting & Market Regime Context (JWT + RBAC + Ownership enforced)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.backtesting.schemas import (
    BacktestConfigRequest,
    BacktestRunRequest,
    HistoricalCandleInput,
    RegimeConfig,
)
from app.backtesting.service import BacktestingService
from app.core.exceptions import IFIException
from app.database.session import get_db_session
from app.security.dependencies import require_permission
from app.security.enums import PermissionCode
from app.security.schemas import AuthenticatedPrincipal

router = APIRouter(prefix="/backtesting", tags=["Backtesting & Market Regimes"])


class RegimeAnalysisRequest(BaseModel):
    candles: list[HistoricalCandleInput] = Field(min_length=1)
    regime_config: RegimeConfig | None = None


def _get_service(request: Request) -> BacktestingService:
    svc = getattr(request.app.state, "backtesting_service", None)
    if svc is None:
        svc = BacktestingService(
            settings=request.app.state.settings,
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
            event_backbone=getattr(request.app.state, "event_backbone_service", None),
            monitoring_service=getattr(request.app.state, "monitoring_service", None),
        )
        request.app.state.backtesting_service = svc
    return svc


@router.get("/health", summary="Backtesting engine health and safety status")
async def backtesting_health(
    request: Request,
    _: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
) -> dict[str, Any]:
    _get_service(request)
    settings = getattr(request.app.state, "settings", None)
    if bool(getattr(settings, "ENABLE_LIVE_TRADING", False)):
        raise IFIException(
            status_code=403,
            error_code="LIVE_TRADING_DISABLED",
            message="ENABLE_LIVE_TRADING must remain false.",
        )
    return {
        "status": "healthy",
        "research_only": True,
        "live_trading_enabled": False,
        "engine_version": "3.7.0",
    }


@router.get("/configurations", summary="List persisted backtest configurations")
async def list_configurations(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = await svc.list_configurations(limit=limit, offset=offset, session=session)
    return {"items": items, "total": len(items), "limit": limit, "offset": offset}


@router.post("/configurations", summary="Create and persist a backtest configuration")
async def create_configuration(
    body: BacktestConfigRequest,
    request: Request,
    _: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_CREATE)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    cfg = await svc.create_configuration(req=body, session=session)
    await session.commit()
    return {
        "config_id": str(cfg.config_id),
        "name": cfg.name,
        "market": cfg.market,
        "timeframe": cfg.timeframe,
        "config_version": cfg.config_version,
        "created_at": cfg.created_at.isoformat(),
    }


@router.get("/runs", summary="List backtest runs owned by the authenticated user")
async def list_runs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = await svc.list_runs(
        limit=limit,
        offset=offset,
        session=session,
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin,
    )
    return {"items": [r.model_dump(mode="json") for r in items], "total": len(items)}


@router.post("/runs", summary="Execute a deterministic backtest run")
async def create_run(
    body: BacktestRunRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_CREATE)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    try:
        summary = await svc.execute_run(
            req=body,
            session=session,
            owner_user_id=principal.user_id,
        )
        await session.commit()
        return summary.model_dump(mode="json")
    except Exception:
        await session.rollback()
        raise


@router.get("/runs/{run_id}", summary="Get backtest run summary")
async def get_run(
    run_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    summary = await svc.get_run(
        run_id=run_id,
        session=session,
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin,
    )
    return summary.model_dump(mode="json")


@router.get("/runs/{run_id}/performance", summary="Get backtest performance & risk-adjusted metrics")
async def get_run_performance(
    run_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    summary = await svc.get_run(
        run_id=run_id,
        session=session,
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin,
    )
    return {
        "run_id": str(summary.run_id),
        "status": summary.status.value,
        "is_synthetic": summary.is_synthetic,
        "performance": summary.performance.model_dump(mode="json"),
        "regime_breakdown": [g.model_dump(mode="json") for g in summary.regime_breakdown],
    }


@router.get("/runs/{run_id}/trades", summary="List simulated backtest trades")
async def get_run_trades(
    run_id: UUID,
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    await svc.get_run(
        run_id=run_id, session=session, owner_user_id=principal.user_id, allow_all=principal.is_super_admin
    )
    items = await svc.list_trades(run_id=run_id, limit=limit, offset=offset, session=session)
    return {"items": items, "total": len(items)}


@router.get("/runs/{run_id}/equity-curve", summary="Get backtest equity curve observations")
async def get_run_equity_curve(
    run_id: UUID,
    request: Request,
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    await svc.get_run(
        run_id=run_id, session=session, owner_user_id=principal.user_id, allow_all=principal.is_super_admin
    )
    items = await svc.list_equity_curve(run_id=run_id, limit=limit, offset=offset, session=session)
    return {"items": items, "total": len(items)}


@router.get("/runs/{run_id}/drawdown", summary="Get backtest drawdown series")
async def get_run_drawdown(
    run_id: UUID,
    request: Request,
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    await svc.get_run(
        run_id=run_id, session=session, owner_user_id=principal.user_id, allow_all=principal.is_super_admin
    )
    items = await svc.list_equity_curve(run_id=run_id, limit=limit, offset=offset, session=session)
    dd = [{"timestamp": p["timestamp"], "drawdown_pct": p["drawdown_pct"], "regime": p["regime"]} for p in items]
    return {"items": dd, "total": len(dd)}


@router.get("/runs/{run_id}/regimes", summary="Get point-in-time market regime observations for a run")
async def get_run_regimes(
    run_id: UUID,
    request: Request,
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    await svc.get_run(
        run_id=run_id, session=session, owner_user_id=principal.user_id, allow_all=principal.is_super_admin
    )
    items = await svc.list_regimes(run_id=run_id, limit=limit, offset=offset, session=session)
    return {"items": items, "total": len(items)}


@router.get("/runs/{run_id}/signals", summary="Get institutional-flow signal forward-return evaluations")
async def get_run_signals(
    run_id: UUID,
    request: Request,
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    summary = await svc.get_run(
        run_id=run_id, session=session, owner_user_id=principal.user_id, allow_all=principal.is_super_admin
    )
    items = await svc.list_signal_evaluations(run_id=run_id, limit=limit, offset=offset, session=session)
    return {
        "summary": summary.signal_summary.model_dump(mode="json"),
        "items": items,
        "total": len(items),
    }


@router.get("/instruments/coverage", summary="Report actual persisted historical data coverage")
async def get_coverage(
    request: Request,
    _: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    return await svc.get_instrument_coverage(session=session)


@router.post("/regime-analysis", summary="Run deterministic point-in-time market regime classification")
async def run_regime_analysis(
    body: RegimeAnalysisRequest,
    request: Request,
    _: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.BACKTESTING_READ)),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.analyze_regimes_stateless(candles=body.candles, regime_config=body.regime_config)
    return {"items": items, "total": len(items)}
