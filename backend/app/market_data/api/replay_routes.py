"""API routes for M2.4.4 Historical Replay & Recovery Engine."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope
from app.entitlements.policy import DataAccessDeniedError
from app.market_data.replay.schemas import ReplayJobCreateRequest
from app.market_data.replay.service import HistoricalReplayService

router = APIRouter(prefix="/market-flow/replay", tags=["Historical Replay & Recovery"])


def _get_service(request: Request) -> HistoricalReplayService:
    svc = getattr(request.app.state, "replay_service", None)
    if svc is None:
        svc = HistoricalReplayService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
            orchestration_service=getattr(request.app.state, "orchestration_service", None),
            redis_client=getattr(request.app.state, "redis_client", None),
        )
        request.app.state.replay_service = svc
    return svc


@router.get("/health", summary="Historical replay engine health summary")
async def get_replay_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return svc.health_summary()


@router.post("/jobs", summary="Create a historical replay or rebuild job")
async def create_replay_job(
    request: Request,
    payload: ReplayJobCreateRequest,
) -> dict[str, Any]:
    svc = _get_service(request)
    try:
        job = await svc.create_job(payload)
    except DataAccessDeniedError as exc:
        raise IFIException(status_code=403, error_code="ENTITLEMENT_DENIED", message=str(exc)) from exc
    except ValueError as exc:
        raise IFIException(status_code=422, error_code="INVALID_REPLAY_REQUEST", message=str(exc)) from exc
    return job.model_dump(mode="json")


@router.get("/jobs", summary="List historical replay jobs with scope isolation")
async def list_replay_jobs(
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.list_jobs(scope=scope)
    return {"items": [j.model_dump(mode="json") for j in items], "total": len(items)}


@router.get("/jobs/{replay_id}", summary="Get replay job details")
async def get_replay_job(
    request: Request,
    replay_id: UUID,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    job = svc.get_job(replay_id, scope=scope)
    if job is None:
        raise IFIException(status_code=404, error_code="REPLAY_JOB_NOT_FOUND", message=f"Replay job {replay_id} not found")
    return job.model_dump(mode="json")


@router.get("/jobs/{replay_id}/checkpoints", summary="List checkpoints for a replay job")
async def list_replay_checkpoints(
    request: Request,
    replay_id: UUID,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    if svc.get_job(replay_id, scope=scope) is None:
        raise IFIException(status_code=404, error_code="REPLAY_JOB_NOT_FOUND", message=f"Replay job {replay_id} not found")
    items = svc.list_checkpoints(replay_id, scope=scope)
    return {"items": [c.model_dump(mode="json") for c in items], "total": len(items)}


@router.post("/jobs/{replay_id}/pause", summary="Pause a replay job")
async def pause_replay_job(
    request: Request,
    replay_id: UUID,
    actor: str = Query(default="operator"),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    if svc.get_job(replay_id, scope=scope) is None:
        raise IFIException(status_code=404, error_code="REPLAY_JOB_NOT_FOUND", message=f"Replay job {replay_id} not found")
    job = await svc.pause_job(replay_id, actor=actor)
    return job.model_dump(mode="json")


@router.post("/jobs/{replay_id}/resume", summary="Resume a paused or failed replay job from checkpoint")
async def resume_replay_job(
    request: Request,
    replay_id: UUID,
    actor: str = Query(default="operator"),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    if svc.get_job(replay_id, scope=scope) is None:
        raise IFIException(status_code=404, error_code="REPLAY_JOB_NOT_FOUND", message=f"Replay job {replay_id} not found")
    try:
        job = await svc.execute_job(replay_id, actor=actor)
    except DataAccessDeniedError as exc:
        raise IFIException(status_code=403, error_code="ENTITLEMENT_DENIED", message=str(exc)) from exc
    except ValueError as exc:
        raise IFIException(status_code=422, error_code="REPLAY_RESUME_REJECTED", message=str(exc)) from exc
    return job.model_dump(mode="json")


@router.post("/jobs/{replay_id}/cancel", summary="Cancel a replay job safely")
async def cancel_replay_job(
    request: Request,
    replay_id: UUID,
    actor: str = Query(default="operator"),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    if svc.get_job(replay_id, scope=scope) is None:
        raise IFIException(status_code=404, error_code="REPLAY_JOB_NOT_FOUND", message=f"Replay job {replay_id} not found")
    job = await svc.cancel_job(replay_id, actor=actor)
    return job.model_dump(mode="json")


@router.post("/jobs/{replay_id}/restart", summary="Restart a replay job from the beginning")
async def restart_replay_job(
    request: Request,
    replay_id: UUID,
    actor: str = Query(default="operator"),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    if svc.get_job(replay_id, scope=scope) is None:
        raise IFIException(status_code=404, error_code="REPLAY_JOB_NOT_FOUND", message=f"Replay job {replay_id} not found")
    try:
        job = await svc.restart_job(replay_id, actor=actor)
    except DataAccessDeniedError as exc:
        raise IFIException(status_code=403, error_code="ENTITLEMENT_DENIED", message=str(exc)) from exc
    return job.model_dump(mode="json")


@router.get("/jobs/{replay_id}/comparison", summary="Get comparison report for a replay job")
async def get_replay_comparison(
    request: Request,
    replay_id: UUID,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    rep = svc.get_comparison(replay_id, scope=scope)
    if rep is None:
        raise IFIException(status_code=404, error_code="COMPARISON_NOT_FOUND", message=f"Comparison for replay {replay_id} not found")
    return rep.model_dump(mode="json")


@router.post("/jobs/{replay_id}/promote", summary="Explicitly promote validated replay results")
async def promote_replay_results(
    request: Request,
    replay_id: UUID,
    actor: str = Query(default="operator"),
    target_scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    if svc.get_job(replay_id, scope=scope) is None:
        raise IFIException(status_code=404, error_code="REPLAY_JOB_NOT_FOUND", message=f"Replay job {replay_id} not found")
    try:
        status = svc.promote_results(replay_id=replay_id, actor=actor, target_scope=target_scope)
    except DataAccessDeniedError as exc:
        raise IFIException(status_code=403, error_code="PROMOTION_DENIED", message=str(exc)) from exc
    return {"replay_id": str(replay_id), "promotion_status": status.value}


@router.get("/coverage", summary="Inspect available historical coverage for replay")
async def get_replay_coverage(
    request: Request,
    provider_code: str = Query(...),
    market: str | None = Query(default=None),
    timeframe: str = Query(default="1m"),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    cov = svc.get_coverage(
        provider_code=provider_code, market=market, timeframe=timeframe, scope=scope
    )
    return cov.model_dump(mode="json")
