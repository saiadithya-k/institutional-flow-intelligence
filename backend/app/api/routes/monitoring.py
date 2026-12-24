"""API routes for M2.4.5 Pipeline Monitoring & Diagnostics."""

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.monitoring.enums import DiagnosticFailureCategory
from app.monitoring.service import PipelineMonitoringService
from app.services.health_service import get_database_health, get_redis_health

router = APIRouter(prefix="/monitoring", tags=["Pipeline Monitoring & Diagnostics"])


def _get_service(request: Request) -> PipelineMonitoringService:
    svc = getattr(request.app.state, "monitoring_service", None)
    if svc is None:
        svc = PipelineMonitoringService(
            orchestration_service=getattr(request.app.state, "orchestration_service", None),
            event_backbone_service=getattr(request.app.state, "event_backbone_service", None),
            scheduler_service=getattr(request.app.state, "scheduler_service", None),
            replay_service=getattr(request.app.state, "replay_service", None),
            provider_registry=getattr(request.app.state, "provider_registry", None),
            db_engine=getattr(request.app.state, "db_engine", None),
            redis_client=getattr(request.app.state, "redis_client", None),
        )
        request.app.state.monitoring_service = svc
    return svc


@router.get("/health", summary="Service vs processing health summary")
async def get_monitoring_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    db_ok = True
    redis_ok = True
    if getattr(request.app.state, "db_engine", None) is not None:
        try:
            db_h = await get_database_health(request.app.state.db_engine)
            db_ok = db_h.status == "healthy"
        except Exception:
            db_ok = False
    if getattr(request.app.state, "redis_client", None) is not None:
        try:
            rd_h = await get_redis_health(request.app.state.redis_client)
            redis_ok = rd_h.status == "healthy"
        except Exception:
            redis_ok = False
    return svc.health_summary(database_healthy=db_ok, redis_healthy=redis_ok).model_dump(mode="json")


@router.get("/pipelines", summary="List monitored pipeline executions")
async def list_monitored_pipelines(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.list_pipelines()
    return {"items": [p.model_dump(mode="json") for p in items], "total": len(items)}


@router.get("/pipelines/{execution_id}", summary="Get pipeline execution telemetry")
async def get_monitored_pipeline(request: Request, execution_id: UUID) -> dict[str, Any]:
    svc = _get_service(request)
    item = svc.get_pipeline(execution_id)
    if item is None:
        raise IFIException(
            status_code=404,
            error_code="PIPELINE_EXECUTION_NOT_FOUND",
            message=f"Pipeline execution {execution_id} not found.",
        )
    return item.model_dump(mode="json")


@router.get("/events", summary="Redis Streams event backbone telemetry")
async def get_monitored_events(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return svc.get_event_backbone_snapshot().model_dump(mode="json")


@router.get("/consumers", summary="Registered stream consumers & inactivity checks")
async def list_monitored_consumers(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.list_consumers()
    return {"items": [c.model_dump(mode="json") for c in items], "total": len(items)}


@router.get("/scheduler", summary="Scheduler jobs & worker availability telemetry")
async def get_monitored_scheduler(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return svc.get_scheduler_snapshot().model_dump(mode="json")


@router.get("/replay", summary="Historical replay progress & recovery telemetry")
async def get_monitored_replay(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return svc.get_replay_snapshot().model_dump(mode="json")


@router.get("/providers", summary="Provider availability, freshness, and error telemetry")
async def list_monitored_providers(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.list_providers()
    return {"items": [p.model_dump(mode="json") for p in items], "total": len(items)}


@router.get("/diagnostics", summary="Filterable diagnostic records & active alerts")
async def list_diagnostics(
    request: Request,
    component: str | None = Query(default=None),
    status: str | None = Query(default=None),
    error_category: DiagnosticFailureCategory | None = Query(default=None),
    instrument_id: int | None = Query(default=None),
    execution_id: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
) -> dict[str, Any]:
    svc = _get_service(request)
    diags = svc.list_diagnostics(
        component=component,
        status=status,
        error_category=error_category,
        instrument_id=instrument_id,
        execution_id=execution_id,
        start_time=start_time,
        end_time=end_time,
    )
    alerts = svc.list_alerts(active_only=True)
    return {
        "diagnostics": [d.model_dump(mode="json") for d in diags],
        "alerts": [a.model_dump(mode="json") for a in alerts],
        "total_diagnostics": len(diags),
        "total_alerts": len(alerts),
    }


@router.get("/metrics", summary="Aggregate monitoring metrics snapshot")
async def get_monitoring_metrics(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return svc.metrics_snapshot().model_dump(mode="json")


@router.get("/agents", summary="List operational IFI agents and execution telemetry")
async def list_monitored_agents(request: Request) -> dict[str, Any]:
    bootstrap = getattr(request.app.state, "agent_bootstrap", None)
    if bootstrap is None:
        return {"items": [], "total": 0}
    items = bootstrap.list_agent_telemetry()
    return {"items": items, "total": len(items)}


@router.get("/risk-paper", summary="Non-private risk evaluation and paper execution telemetry")
async def get_risk_paper_monitoring(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return svc.get_risk_paper_snapshot().model_dump(mode="json")
