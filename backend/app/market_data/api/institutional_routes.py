"""Read-only API routes for M2.3.3 Institutional Activity Detection Engine."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import enforce_shared_pipeline_access
from app.market_data.institutional.enums import (
    CandidateLifecycleStatus,
    CandidateType,
    DetectionConfidenceCategory,
    DetectionDirection,
)
from app.market_data.institutional.service import InstitutionalActivityService

router = APIRouter(prefix="/institutional-activity", tags=["Institutional Activity Detection"])


def _get_service(request: Request) -> InstitutionalActivityService:
    svc = getattr(request.app.state, "institutional_activity_service", None)
    if svc is None:
        svc = InstitutionalActivityService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
        )
        request.app.state.institutional_activity_service = svc
    return svc


def _enforce_scope(
    request: Request,
    provider_code: str | None,
    scope: DataAccessScope,
) -> None:
    if provider_code:
        is_personal = scope == DataAccessScope.PERSONAL or provider_code.strip().upper() == "UPSTOX"
        enforce_shared_pipeline_access(
            getattr(request.app.state, "data_access_policy_service", None),
            provider_code,
            purposes=[DataPurpose.ANALYTICS],
            target_scope=scope,
            target_is_shared_pipeline=not is_personal,
        )


@router.get("/candidates", summary="List institutional activity candidates")
async def list_candidates(
    request: Request,
    market: str | None = Query(default=None),
    instrument: str | None = Query(default=None),
    direction: DetectionDirection | None = Query(default=None),
    candidate_type: CandidateType | None = Query(default=None),
    lifecycle_status: CandidateLifecycleStatus | None = Query(default=None),
    confidence: DetectionConfidenceCategory | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    _enforce_scope(request, provider, scope)
    svc = _get_service(request)
    items = svc.engine.list_candidates()
    if scope != DataAccessScope.PERSONAL:
        items = [c for c in items if c.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [c for c in items if c.market == market.strip().upper()]
    if instrument:
        items = [c for c in items if c.provider_instrument_key == instrument.strip()]
    if direction:
        items = [c for c in items if c.direction == direction]
    if candidate_type:
        items = [c for c in items if c.candidate_type == candidate_type]
    if lifecycle_status:
        items = [c for c in items if c.lifecycle_status == lifecycle_status]
    if confidence:
        items = [c for c in items if c.confidence_category == confidence]
    if timeframe:
        items = [c for c in items if c.timeframe == timeframe.strip().lower()]
    if provider:
        items = [c for c in items if c.provider_code == provider.strip().upper()]
    if start_time:
        items = [c for c in items if c.last_updated_at >= start_time]
    if end_time:
        items = [c for c in items if c.last_updated_at <= end_time]

    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [c.model_dump(mode="json") for c in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/candidates/{candidate_id}", summary="Get candidate details by ID")
async def get_candidate(
    candidate_id: str,
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    cand = svc.engine.get_candidate(candidate_id)
    if cand is None or (scope != DataAccessScope.PERSONAL and cand.data_classification.value == "PERSONAL_RESTRICTED"):
        raise IFIException(
            message=f"Candidate '{candidate_id}' not found.",
            status_code=404,
            error_code="candidate_not_found",
        )
    return cand.model_dump(mode="json")


@router.get("/instruments/{instrument_key:path}/summary", summary="Per-instrument candidate summary")
async def instrument_summary(
    instrument_key: str,
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = [
        c
        for c in svc.engine.list_candidates()
        if c.provider_instrument_key == instrument_key
        and (scope == DataAccessScope.PERSONAL or c.data_classification.value != "PERSONAL_RESTRICTED")
    ]
    return {
        "instrument_key": instrument_key,
        "total_candidates": len(items),
        "candidates": [c.model_dump(mode="json") for c in items],
    }


@router.get("/detectors", summary="List registered institutional activity detectors")
async def list_detectors() -> dict[str, Any]:
    return {
        "detectors": [
            {"name": "volume_anomaly", "category": "VOLUME_ANOMALY", "description": "Classified volume surge vs historical baseline"},
            {"name": "value_anomaly", "category": "VALUE_ANOMALY", "description": "Currency-isolated notional value surge"},
            {"name": "sustained_flow", "category": "SUSTAINED_FLOW", "description": "Consecutive directional flow windows"},
            {"name": "large_trade", "category": "LARGE_TRADE_ACTIVITY", "description": "Robust median/MAD large execution detector"},
            {"name": "repeated_activity", "category": "REPEATED_ACTIVITY", "description": "Segmented directional burst frequency"},
            {"name": "price_flow_divergence", "category": "PRICE_FLOW_DIVERGENCE", "description": "Price return vs classified flow divergence"},
            {"name": "accumulation_distribution", "category": "ACCUMULATION_DISTRIBUTION_HYPOTHESIS", "description": "Multi-evidence accumulation/distribution hypotheses"},
        ]
    }


@router.get("/evidence", summary="List recent structured detector evidence")
async def list_evidence(
    request: Request,
    instrument: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    limit: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    svc = _get_service(request)
    cands = svc.engine.list_candidates()
    if scope != DataAccessScope.PERSONAL:
        cands = [c for c in cands if c.data_classification.value != "PERSONAL_RESTRICTED"]
    if instrument:
        cands = [c for c in cands if c.provider_instrument_key == instrument.strip()]
    ev = [e.model_dump(mode="json") for c in cands for e in c.evidence_records][:limit]
    return {"items": ev, "total": len(ev)}


@router.get("/health", summary="Institutional Activity Detection Engine health")
async def institutional_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return {
        "status": "healthy",
        "metrics": svc.metrics().model_dump(),
        "published_events": svc.published_events,
    }
