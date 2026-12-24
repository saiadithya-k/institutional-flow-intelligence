"""Read-only API routes for M2.3.5 Multi-Timeframe Confirmation Engine."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import enforce_shared_pipeline_access
from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConfirmationLifecycleStatus,
    TimeframeDirection,
)
from app.market_data.confirmation.service import MultiTimeframeConfirmationService

router = APIRouter(prefix="/market-flow/confirmation", tags=["Multi-Timeframe Confirmation"])


def _get_service(request: Request) -> MultiTimeframeConfirmationService:
    svc = getattr(request.app.state, "confirmation_service", None)
    if svc is None:
        svc = MultiTimeframeConfirmationService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
        )
        request.app.state.confirmation_service = svc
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


@router.get("/health", summary="Multi-Timeframe Confirmation Engine health and metrics")
async def get_confirmation_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return {
        "status": "healthy",
        "calculation_version": svc.engine.config.calculation_version,
        "supported_timeframes": ["1m", "5m", "15m", "1h", "4h", "1d"],
        "metrics": svc.metrics().model_dump(mode="json"),
    }


@router.get("", summary="List multi-timeframe confirmations with filters and pagination")
async def list_confirmations(
    request: Request,
    market: str | None = Query(default=None),
    instrument: str | None = Query(default=None),
    direction: TimeframeDirection | None = Query(default=None),
    confirmation_category: ConfirmationCategory | None = Query(default=None),
    min_eligible_timeframes: int | None = Query(default=None, ge=0, le=6),
    min_confidence: float | None = Query(default=None, ge=0.0, le=100.0),
    lifecycle_status: ConfirmationLifecycleStatus | None = Query(default=None),
    provider: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    _enforce_scope(request, provider, scope)
    svc = _get_service(request)
    items = svc.engine.list_latest()
    if scope != DataAccessScope.PERSONAL:
        items = [c for c in items if c.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [c for c in items if c.market == market.strip().upper()]
    if instrument:
        items = [c for c in items if c.provider_instrument_key == instrument.strip()]
    if direction:
        items = [c for c in items if c.overall_direction == direction]
    if confirmation_category:
        items = [c for c in items if c.confirmation_category == confirmation_category]
    if min_eligible_timeframes is not None:
        items = [c for c in items if c.eligible_timeframe_count >= min_eligible_timeframes]
    if min_confidence is not None:
        items = [c for c in items if c.evidence_confidence >= min_confidence]
    if lifecycle_status:
        items = [c for c in items if c.lifecycle_status == lifecycle_status]
    if provider:
        items = [c for c in items if c.provider_code == provider.strip().upper()]
    if start_time:
        items = [c for c in items if c.evaluation_cutoff >= start_time]
    if end_time:
        items = [c for c in items if c.evaluation_cutoff <= end_time]

    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [c.model_dump(mode="json") for c in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{instrument_key}", summary="Get latest multi-timeframe confirmation for an instrument")
async def get_instrument_confirmation(
    request: Request,
    instrument_key: str,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_instrument_latest(instrument_key.strip())
    if scope != DataAccessScope.PERSONAL:
        items = [c for c in items if c.data_classification.value != "PERSONAL_RESTRICTED"]
    if not items:
        raise IFIException(
            status_code=404,
            error_code="CONFIRMATION_NOT_FOUND",
            message=f"No confirmation found for instrument {instrument_key}",
        )
    return {
        "instrument_key": instrument_key,
        "items": [c.model_dump(mode="json") for c in items],
        "total": len(items),
    }


@router.get("/{instrument_key}/history", summary="Get confirmation history for an instrument")
async def get_instrument_confirmation_history(
    request: Request,
    instrument_key: str,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_instrument_history(instrument_key.strip())
    if scope != DataAccessScope.PERSONAL:
        items = [c for c in items if c.data_classification.value != "PERSONAL_RESTRICTED"]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "instrument_key": instrument_key,
        "items": [c.model_dump(mode="json") for c in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{instrument_key}/timeframes", summary="Get per-timeframe evaluations and eligibility")
async def get_instrument_confirmation_timeframes(
    request: Request,
    instrument_key: str,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_instrument_latest(instrument_key.strip())
    if scope != DataAccessScope.PERSONAL:
        items = [c for c in items if c.data_classification.value != "PERSONAL_RESTRICTED"]
    if not items:
        raise IFIException(
            status_code=404,
            error_code="CONFIRMATION_NOT_FOUND",
            message=f"No timeframe evaluations found for instrument {instrument_key}",
        )
    latest = items[-1]
    return {
        "instrument_key": latest.provider_instrument_key,
        "evaluation_cutoff": latest.evaluation_cutoff.isoformat(),
        "timeframes": [t.model_dump(mode="json") for t in latest.timeframe_evaluations],
    }


@router.get("/{instrument_key}/conflicts", summary="Get detected timeframe conflicts")
async def get_instrument_confirmation_conflicts(
    request: Request,
    instrument_key: str,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_instrument_latest(instrument_key.strip())
    if scope != DataAccessScope.PERSONAL:
        items = [c for c in items if c.data_classification.value != "PERSONAL_RESTRICTED"]
    if not items:
        raise IFIException(
            status_code=404,
            error_code="CONFIRMATION_NOT_FOUND",
            message=f"No conflicts found for instrument {instrument_key}",
        )
    latest = items[-1]
    return {
        "instrument_key": latest.provider_instrument_key,
        "evaluation_cutoff": latest.evaluation_cutoff.isoformat(),
        "conflicts": [c.model_dump(mode="json") for c in latest.conflicts],
        "total": len(latest.conflicts),
    }
