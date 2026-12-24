"""Read-only API routes for M2.3.4 Flow Strength Scoring Engine."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import enforce_shared_pipeline_access
from app.market_data.flow_scoring.enums import (
    ActivityIntensityBand,
    EvidenceConfidenceBand,
    ScoreStatus,
    StrengthBand,
)
from app.market_data.flow_scoring.service import FlowStrengthScoringService

router = APIRouter(prefix="/market-flow/strength", tags=["Flow Strength Scoring"])


def _get_service(request: Request) -> FlowStrengthScoringService:
    svc = getattr(request.app.state, "flow_strength_service", None)
    if svc is None:
        svc = FlowStrengthScoringService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
        )
        request.app.state.flow_strength_service = svc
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


@router.get("/health", summary="Flow Strength Scoring Engine health and metrics")
async def get_strength_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return {
        "status": "healthy",
        "calculation_version": svc.engine.config.calculation_version,
        "supported_timeframes": ["1m", "5m", "15m", "1h", "4h", "1d"],
        "metrics": svc.metrics().model_dump(mode="json"),
    }


@router.get("", summary="List flow strength scores with filters and bounded pagination")
async def list_strength_scores(
    request: Request,
    market: str | None = Query(default=None),
    instrument: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    buying_band: StrengthBand | None = Query(default=None),
    selling_band: StrengthBand | None = Query(default=None),
    activity_intensity: ActivityIntensityBand | None = Query(default=None),
    confidence: EvidenceConfidenceBand | None = Query(default=None),
    score_status: ScoreStatus | None = Query(default=None),
    provider: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    _enforce_scope(request, provider, scope)
    svc = _get_service(request)
    items = svc.engine.list_latest_scores()
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [s for s in items if s.market == market.strip().upper()]
    if instrument:
        items = [s for s in items if s.provider_instrument_key == instrument.strip()]
    if timeframe:
        items = [s for s in items if s.timeframe == timeframe.strip().lower()]
    if buying_band:
        items = [s for s in items if s.buying_band == buying_band]
    if selling_band:
        items = [s for s in items if s.selling_band == selling_band]
    if activity_intensity:
        items = [s for s in items if s.activity_intensity_band == activity_intensity]
    if confidence:
        items = [s for s in items if s.confidence_band == confidence]
    if score_status:
        items = [s for s in items if s.score_status == score_status]
    if provider:
        items = [s for s in items if s.provider_code == provider.strip().upper()]
    if start_time:
        items = [s for s in items if s.window_end >= start_time]
    if end_time:
        items = [s for s in items if s.window_start <= end_time]

    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [s.model_dump(mode="json") for s in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{instrument_key}", summary="Get latest flow strength scores for an instrument")
async def get_instrument_strength(
    request: Request,
    instrument_key: str,
    timeframe: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_instrument_scores(instrument_key.strip())
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    if timeframe:
        items = [s for s in items if s.timeframe == timeframe.strip().lower()]
    if not items:
        raise IFIException(
            status_code=404,
            error_code="FLOW_STRENGTH_SCORE_NOT_FOUND",
            message=f"No flow strength score found for instrument {instrument_key}",
        )
    return {
        "instrument_key": instrument_key,
        "items": [s.model_dump(mode="json") for s in items],
        "total": len(items),
    }


@router.get("/{instrument_key}/history", summary="Get flow strength score history for an instrument")
async def get_instrument_strength_history(
    request: Request,
    instrument_key: str,
    timeframe: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_instrument_history(
        instrument_key.strip(),
        timeframe=timeframe.strip().lower() if timeframe else None,
    )
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "instrument_key": instrument_key,
        "items": [s.model_dump(mode="json") for s in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get(
    "/{instrument_key}/explanation",
    summary="Get deterministic explanation and component contributions for an instrument",
)
async def get_instrument_strength_explanation(
    request: Request,
    instrument_key: str,
    timeframe: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_instrument_scores(instrument_key.strip())
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    if timeframe:
        items = [s for s in items if s.timeframe == timeframe.strip().lower()]
    if not items:
        raise IFIException(
            status_code=404,
            error_code="FLOW_STRENGTH_SCORE_NOT_FOUND",
            message=f"No flow strength explanation found for instrument {instrument_key}",
        )
    latest = items[-1]
    return {
        "instrument_key": latest.provider_instrument_key,
        "timeframe": latest.timeframe,
        "score_status": latest.score_status.value,
        "buying_strength": latest.buying_strength,
        "selling_strength": latest.selling_strength,
        "activity_intensity": latest.activity_intensity,
        "net_directional_bias": latest.net_directional_bias,
        "evidence_confidence": latest.evidence_confidence,
        "explanation": latest.explanation,
        "component_contributions": [c.model_dump(mode="json") for c in latest.component_contributions],
        "normalized_features": latest.normalized_features,
        "component_weights": latest.component_weights,
        "applied_caps": latest.applied_caps,
        "missing_evidence": latest.missing_evidence,
        "reason_codes": latest.reason_codes,
        "calculation_version": latest.calculation_version,
    }
