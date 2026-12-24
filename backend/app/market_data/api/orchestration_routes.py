"""API routes for M2.4.1 End-to-End Intelligence Pipeline Orchestrator."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import enforce_shared_pipeline_access
from app.market_data.orchestration.enums import PipelineState
from app.market_data.orchestration.service import IntelligencePipelineService

router = APIRouter(prefix="/market-flow/orchestration", tags=["Pipeline Orchestration"])


def _get_service(request: Request) -> IntelligencePipelineService:
    svc = getattr(request.app.state, "orchestration_service", None)
    if svc is None:
        svc = IntelligencePipelineService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
        )
        request.app.state.orchestration_service = svc
    return svc


@router.get("/health", summary="Orchestration engine health and metrics")
async def get_orchestration_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return {
        "status": "healthy",
        "pipeline_definition_version": svc.orchestrator.definition.version,
        "metrics": svc.metrics().model_dump(mode="json"),
    }


@router.get("/pipelines", summary="List registered pipeline definitions and stages")
async def list_pipelines(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return {
        "items": [svc.orchestrator.definition.model_dump(mode="json")],
        "total": 1,
    }


@router.get("/runs", summary="List pipeline runs with filtering and pagination")
async def list_runs(
    request: Request,
    market: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    state: PipelineState | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    if provider:
        is_personal = scope == DataAccessScope.PERSONAL or provider.strip().upper() == "UPSTOX"
        enforce_shared_pipeline_access(
            getattr(request.app.state, "data_access_policy_service", None),
            provider,
            purposes=[DataPurpose.ANALYTICS],
            target_scope=scope,
            target_is_shared_pipeline=not is_personal,
        )
    svc = _get_service(request)
    items = svc.orchestrator.list_runs()
    if scope != DataAccessScope.PERSONAL:
        items = [r for r in items if r.context.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [r for r in items if r.context.market == market.strip().upper()]
    if provider:
        items = [r for r in items if r.context.provider_code == provider.strip().upper()]
    if state:
        items = [r for r in items if r.state == state]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [r.model_dump(mode="json") for r in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/runs/{run_id}", summary="Get pipeline run details by run_id")
async def get_run(
    request: Request,
    run_id: UUID,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    run = svc.orchestrator.get_run(run_id)
    if run is None or (
        scope != DataAccessScope.PERSONAL
        and run.context.data_classification.value == "PERSONAL_RESTRICTED"
    ):
        raise IFIException(status_code=404, error_code="PIPELINE_RUN_NOT_FOUND", message=f"Pipeline run {run_id} not found")
    return run.model_dump(mode="json")


@router.get("/runs/{run_id}/stages", summary="Get stage execution records for a pipeline run")
async def get_run_stages(
    request: Request,
    run_id: UUID,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    run = svc.orchestrator.get_run(run_id)
    if run is None or (
        scope != DataAccessScope.PERSONAL
        and run.context.data_classification.value == "PERSONAL_RESTRICTED"
    ):
        raise IFIException(status_code=404, error_code="PIPELINE_RUN_NOT_FOUND", message=f"Pipeline run {run_id} not found")
    return {
        "pipeline_run_id": str(run_id),
        "state": run.state.value,
        "stages": [s.model_dump(mode="json") for s in run.stages],
        "total": len(run.stages),
    }


@router.post("/runs/{run_id}/resume", summary="Safely resume a retry-eligible failed pipeline run")
async def resume_run(
    request: Request,
    run_id: UUID,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    run = svc.orchestrator.get_run(run_id)
    if run is None or (
        scope != DataAccessScope.PERSONAL
        and run.context.data_classification.value == "PERSONAL_RESTRICTED"
    ):
        raise IFIException(status_code=404, error_code="PIPELINE_RUN_NOT_FOUND", message=f"Pipeline run {run_id} not found")
    try:
        resumed = await svc.resume_run(run_id, persist=False, publish_event=False)
    except ValueError as exc:
        raise IFIException(status_code=409, error_code="PIPELINE_RESUME_REJECTED", message=str(exc)) from exc
    return resumed.model_dump(mode="json")
