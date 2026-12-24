"""API routes for M2.3.8 Institutional Flow Signal & Alert Engine."""

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import enforce_shared_pipeline_access
from app.market_data.signals.enums import (
    SignalCategory,
    SignalDirection,
    SignalLifecycleStatus,
    SignalSeverity,
)
from app.market_data.signals.service import InstitutionalFlowSignalService

router = APIRouter(prefix="/market-flow/signals", tags=["Flow Signals & Alerts"])


def _get_service(request: Request) -> InstitutionalFlowSignalService:
    svc = getattr(request.app.state, "signal_service", None)
    if svc is None:
        svc = InstitutionalFlowSignalService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
        )
        request.app.state.signal_service = svc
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


@router.get("/health", summary="Signal & Alert Engine health and metrics")
async def get_signals_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return {
        "status": "healthy",
        "calculation_version": "2.3.8",
        "rule_count": len(svc.engine.rule_registry.list_rules()),
        "metrics": svc.metrics().model_dump(mode="json"),
    }


@router.get("/active", summary="List active non-terminal signals")
async def list_active_signals(
    request: Request,
    market: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.lifecycle.list_active()
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [s for s in items if s.market == market.strip().upper()]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [s.model_dump(mode="json") for s in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/summary", summary="Get signal counts grouped by severity and lifecycle")
async def get_signals_summary(
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.lifecycle.list_all()
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    by_sev: dict[str, int] = {}
    by_lc: dict[str, int] = {}
    for s in items:
        by_sev[s.severity.value] = by_sev.get(s.severity.value, 0) + 1
        by_lc[s.lifecycle_status.value] = by_lc.get(s.lifecycle_status.value, 0) + 1
    return {"total": len(items), "by_severity": by_sev, "by_lifecycle": by_lc}


@router.get("/rules", summary="List configured signal rules")
async def list_signal_rules(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    rules = svc.engine.rule_registry.list_rules()
    return {"items": [r.model_dump(mode="json") for r in rules], "total": len(rules)}


@router.get("", summary="List signals with filtering and pagination")
async def list_signals(
    request: Request,
    market: str | None = Query(default=None),
    entity_id: str | None = Query(default=None),
    category: SignalCategory | None = Query(default=None),
    direction: SignalDirection | None = Query(default=None),
    severity: SignalSeverity | None = Query(default=None),
    lifecycle_status: SignalLifecycleStatus | None = Query(default=None),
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
    items = svc.engine.lifecycle.list_all()
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [s for s in items if s.market == market.strip().upper()]
    if entity_id:
        items = [s for s in items if s.entity_id == entity_id.strip()]
    if category:
        items = [s for s in items if s.category == category]
    if direction:
        items = [s for s in items if s.direction == direction]
    if severity:
        items = [s for s in items if s.severity == severity]
    if lifecycle_status:
        items = [s for s in items if s.lifecycle_status == lifecycle_status]
    if timeframe:
        items = [s for s in items if s.timeframe == timeframe.strip().lower()]
    if provider:
        items = [s for s in items if s.provider_code == provider.strip().upper()]
    if start_time:
        items = [s for s in items if s.evaluation_timestamp >= start_time]
    if end_time:
        items = [s for s in items if s.evaluation_timestamp <= end_time]

    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [s.model_dump(mode="json") for s in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{signal_id}", summary="Get signal by ID")
async def get_signal(
    request: Request,
    signal_id: UUID,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    rec = svc.engine.lifecycle.get(signal_id)
    if rec is None or (
        scope != DataAccessScope.PERSONAL and rec.data_classification.value == "PERSONAL_RESTRICTED"
    ):
        raise IFIException(status_code=404, error_code="SIGNAL_NOT_FOUND", message=f"Signal {signal_id} not found")
    return rec.model_dump(mode="json")


@router.get("/{signal_id}/history", summary="Get signal lifecycle history")
async def get_signal_history(
    request: Request,
    signal_id: UUID,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    rec = svc.engine.lifecycle.get(signal_id)
    if rec is None or (
        scope != DataAccessScope.PERSONAL and rec.data_classification.value == "PERSONAL_RESTRICTED"
    ):
        raise IFIException(status_code=404, error_code="SIGNAL_NOT_FOUND", message=f"Signal {signal_id} not found")
    return {
        "signal_id": str(signal_id),
        "history": [h.model_dump(mode="json") for h in rec.history],
        "total": len(rec.history),
    }


@router.post("/{signal_id}/acknowledge", summary="Acknowledge an active signal")
async def acknowledge_signal(
    request: Request,
    signal_id: UUID,
    actor: str = Body(default="operator", embed=True),
    note: str | None = Body(default=None, embed=True),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    rec = svc.engine.lifecycle.get(signal_id)
    if rec is None or (
        scope != DataAccessScope.PERSONAL and rec.data_classification.value == "PERSONAL_RESTRICTED"
    ):
        raise IFIException(status_code=404, error_code="SIGNAL_NOT_FOUND", message=f"Signal {signal_id} not found")
    try:
        updated = await svc.acknowledge_signal(signal_id, actor=actor, note=note, publish_event=False)
    except ValueError as exc:
        raise IFIException(status_code=409, error_code="INVALID_SIGNAL_TRANSITION", message=str(exc)) from exc
    return updated.model_dump(mode="json")


@router.post("/{signal_id}/resolve", summary="Resolve a signal")
async def resolve_signal(
    request: Request,
    signal_id: UUID,
    actor: str = Body(default="operator", embed=True),
    note: str | None = Body(default=None, embed=True),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    rec = svc.engine.lifecycle.get(signal_id)
    if rec is None or (
        scope != DataAccessScope.PERSONAL and rec.data_classification.value == "PERSONAL_RESTRICTED"
    ):
        raise IFIException(status_code=404, error_code="SIGNAL_NOT_FOUND", message=f"Signal {signal_id} not found")
    updated = await svc.resolve_signal(signal_id, actor=actor, note=note, publish_event=False)
    return updated.model_dump(mode="json")
