"""API routes for M2.4.3 Real-Time Processing & Window Scheduler."""

from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope
from app.market_data.scheduler.enums import WindowState
from app.market_data.scheduler.service import WindowSchedulerService

router = APIRouter(prefix="/market-flow/scheduler", tags=["Window Scheduler & Workers"])


def _get_service(request: Request) -> WindowSchedulerService:
    svc = getattr(request.app.state, "scheduler_service", None)
    if svc is None:
        svc = WindowSchedulerService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
            orchestration_service=getattr(request.app.state, "orchestration_service", None),
            redis_client=getattr(request.app.state, "redis_client", None),
        )
        request.app.state.scheduler_service = svc
    return svc


@router.get("/health", summary="Scheduler & worker health summary")
async def get_scheduler_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return svc.health_summary()


@router.get("/workers", summary="List supervised stream workers and states")
async def list_workers(
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.list_workers()
    if scope != DataAccessScope.PERSONAL:
        items = [w for w in items if not w.is_personal]
    return {"items": [w.model_dump(mode="json") for w in items], "total": len(items)}


@router.get("/live-feeds", summary="Show whether each live trade feed is on, blocked or off")
async def list_live_feeds(request: Request) -> dict[str, Any]:
    svc = getattr(request.app.state, "live_trade_feeds", None)
    return {"items": svc.status() if svc else []}


@router.get("/windows", summary="List processing windows with filters and pagination")
async def list_windows(
    request: Request,
    market: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    state: WindowState | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.window_manager.list_windows()
    if scope != DataAccessScope.PERSONAL:
        items = [w for w in items if w.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [w for w in items if w.market == market.strip().upper()]
    if timeframe:
        items = [w for w in items if w.timeframe == timeframe.strip().lower()]
    if state:
        items = [w for w in items if w.state == state]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [w.model_dump(mode="json") for w in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/windows/{window_id}", summary="Get processing window details by window_id")
async def get_window(
    request: Request,
    window_id: str,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    win = svc.window_manager.get_window(window_id.strip())
    if win is None or (
        scope != DataAccessScope.PERSONAL and win.data_classification.value == "PERSONAL_RESTRICTED"
    ):
        raise IFIException(status_code=404, error_code="WINDOW_NOT_FOUND", message=f"Window {window_id} not found")
    return win.model_dump(mode="json")


@router.get("/lag", summary="Get backpressure & consumer-group lag status")
async def get_lag(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return {
        "current_lag": svc.backpressure.current_lag,
        "in_flight": svc.backpressure.in_flight,
        "max_in_flight": svc.config.max_in_flight,
        "is_saturated": svc.backpressure.is_saturated,
        "is_degraded": svc.backpressure.is_degraded,
        "degraded_events": svc.backpressure.degraded_events,
    }


@router.get("/checkpoints", summary="List window watermark checkpoints")
async def list_checkpoints(
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.window_manager.list_checkpoints()
    if scope != DataAccessScope.PERSONAL:
        items = [c for c in items if c.data_classification.value != "PERSONAL_RESTRICTED"]
    return {"items": [c.model_dump(mode="json") for c in items], "total": len(items)}


@router.get("/rebuilds", summary="List window rebuild history")
async def list_rebuilds(
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.window_manager.list_rebuilds()
    if scope != DataAccessScope.PERSONAL:
        items = [r for r in items if r.data_classification.value != "PERSONAL_RESTRICTED"]
    return {"items": [r.model_dump(mode="json") for r in items], "total": len(items)}
