"""Operational & observability API routes for M2.4.2 Persistent Event Backbone."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope
from app.events_backbone.schemas import ReplayRequest
from app.events_backbone.service import EventBackboneService

router = APIRouter(prefix="/system/events", tags=["Event Backbone & Reliability"])


def _get_service(request: Request) -> EventBackboneService:
    svc = getattr(request.app.state, "event_backbone_service", None)
    if svc is None:
        svc = EventBackboneService(
            redis_client=getattr(request.app.state, "redis_client", None),
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
        )
        request.app.state.event_backbone_service = svc
    return svc


@router.get("/health", summary="Event backbone health and delivery metrics")
async def get_events_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return {
        "status": "healthy",
        "processing_version": svc.processor.processing_version,
        "dlq_count": len(svc.dlq_service.list_dlq(include_personal=False)),
        "metrics": svc.metrics().model_dump(mode="json"),
    }


@router.get("/streams", summary="List monitored Redis streams and lengths")
async def list_streams(
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    streams = sorted(svc.known_streams)
    if scope != DataAccessScope.PERSONAL:
        streams = [s for s in streams if not s.startswith("ifi:personal:")]
    items = []
    for s in streams:
        try:
            items.append(await svc.consumer_manager.get_stream_stats(stream_name=s))
        except Exception:
            items.append({"stream_name": s, "length": 0, "pending_count": 0})
    return {"items": items, "total": len(items)}


@router.get("/consumers", summary="List registered consumer groups and consumers")
async def list_consumers(
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.consumer_manager.list_consumers()
    if scope != DataAccessScope.PERSONAL:
        items = [c for c in items if not c.stream_name.startswith("ifi:personal:")]
    return {"items": [c.model_dump(mode="json") for c in items], "total": len(items)}


@router.get("/pending", summary="Inspect pending unacknowledged messages for a stream and group")
async def get_pending(
    request: Request,
    stream_name: str = Query(...),
    group_name: str = Query(...),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    if stream_name.startswith("ifi:personal:") and scope != DataAccessScope.PERSONAL:
        raise IFIException(
            status_code=403,
            error_code="PERSONAL_STREAM_FORBIDDEN",
            message="Personal stream inspection requires PERSONAL scope.",
        )
    svc = _get_service(request)
    return await svc.consumer_manager.inspect_pending(stream_name=stream_name, group_name=group_name)


@router.get("/dead-letters", summary="List dead-letter queue records")
async def list_dead_letters(
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.dlq_service.list_dlq(include_personal=(scope == DataAccessScope.PERSONAL))
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [d.model_dump(mode="json") for d in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/dead-letters/{dlq_id}", summary="Get dead-letter record by ID")
async def get_dead_letter(
    request: Request,
    dlq_id: UUID,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    item = svc.dlq_service.get_dlq(dlq_id, include_personal=(scope == DataAccessScope.PERSONAL))
    if item is None:
        raise IFIException(status_code=404, error_code="DLQ_NOT_FOUND", message=f"DLQ record {dlq_id} not found")
    return item.model_dump(mode="json")


@router.get("/deliveries/{event_id}", summary="Get processing & delivery records for an event_id")
async def get_deliveries(
    request: Request,
    event_id: str,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    recs = svc.idempotency.find_by_event_id(event_id.strip())
    if scope != DataAccessScope.PERSONAL:
        recs = [r for r in recs if r.data_classification.value != "PERSONAL_RESTRICTED"]
    return {"event_id": event_id, "items": [r.model_dump(mode="json") for r in recs], "total": len(recs)}


@router.post("/dead-letters/{dlq_id}/replay", summary="Controlled DLQ replay with entitlement & schema checks")
async def replay_dead_letter(
    request: Request,
    dlq_id: UUID,
    body: ReplayRequest = Body(...),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    try:
        res = await svc.replay_dlq(
            dlq_id=dlq_id,
            request=body,
            include_personal=(scope == DataAccessScope.PERSONAL),
        )
    except KeyError as exc:
        raise IFIException(status_code=404, error_code="DLQ_NOT_FOUND", message=str(exc)) from exc
    except ValueError as exc:
        raise IFIException(status_code=409, error_code="DLQ_REPLAY_CONFLICT", message=str(exc)) from exc
    return res.model_dump(mode="json")


@router.post("/dead-letters/{dlq_id}/discard", summary="Explicitly discard a dead-letter record with audit")
async def discard_dead_letter(
    request: Request,
    dlq_id: UUID,
    operator: str = Body(..., embed=True),
    reason: str = Body(..., embed=True),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    try:
        res = svc.dlq_service.discard(
            dlq_id=dlq_id,
            operator=operator,
            reason=reason,
            include_personal=(scope == DataAccessScope.PERSONAL),
        )
    except KeyError as exc:
        raise IFIException(status_code=404, error_code="DLQ_NOT_FOUND", message=str(exc)) from exc
    return res.model_dump(mode="json")
