"""Read-only API routes for M2.3.6 Sector & Market Aggregation Engine."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import enforce_shared_pipeline_access
from app.market_data.aggregation.enums import AggregationStatus
from app.market_data.aggregation.service import SectorMarketAggregationService

router = APIRouter(prefix="/market-flow/aggregation", tags=["Sector & Market Aggregation"])


def _get_service(request: Request) -> SectorMarketAggregationService:
    svc = getattr(request.app.state, "aggregation_service", None)
    if svc is None:
        svc = SectorMarketAggregationService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
        )
        request.app.state.aggregation_service = svc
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


@router.get("/health", summary="Sector & Market Aggregation Engine health and metrics")
async def get_aggregation_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return {
        "status": "healthy",
        "calculation_version": svc.engine.config.calculation_version,
        "supported_timeframes": ["1m", "5m", "15m", "1h", "4h", "1d"],
        "metrics": svc.metrics().model_dump(mode="json"),
    }


@router.get("/markets", summary="List market-level aggregations")
async def list_market_aggregations(
    request: Request,
    market: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    status: AggregationStatus | None = Query(default=None),
    provider: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    _enforce_scope(request, provider, scope)
    svc = _get_service(request)
    items = svc.engine.list_markets()
    if scope != DataAccessScope.PERSONAL:
        items = [m for m in items if m.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [m for m in items if m.market == market.strip().upper()]
    if timeframe:
        items = [m for m in items if m.timeframe == timeframe.strip().lower()]
    if status:
        items = [m for m in items if m.status == status]
    if provider:
        items = [m for m in items if m.provider_code == provider.strip().upper()]
    if start_time:
        items = [m for m in items if m.evaluation_cutoff >= start_time]
    if end_time:
        items = [m for m in items if m.evaluation_cutoff <= end_time]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [m.model_dump(mode="json") for m in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/sectors", summary="List sector-level aggregations")
async def list_sector_aggregations(
    request: Request,
    market: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    status: AggregationStatus | None = Query(default=None),
    provider: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    _enforce_scope(request, provider, scope)
    svc = _get_service(request)
    items = svc.engine.list_sectors()
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [s for s in items if s.market == market.strip().upper()]
    if timeframe:
        items = [s for s in items if s.timeframe == timeframe.strip().lower()]
    if status:
        items = [s for s in items if s.status == status]
    if provider:
        items = [s for s in items if s.provider_code == provider.strip().upper()]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [s.model_dump(mode="json") for s in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/sectors/{sector_id}", summary="Get sector aggregation by sector_id")
async def get_sector_aggregation(
    request: Request,
    sector_id: str,
    market: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_sector(sector_id.strip())
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [s for s in items if s.market == market.strip().upper()]
    if timeframe:
        items = [s for s in items if s.timeframe == timeframe.strip().lower()]
    if not items:
        raise IFIException(
            status_code=404,
            error_code="SECTOR_AGGREGATION_NOT_FOUND",
            message=f"No sector aggregation found for sector {sector_id}",
        )
    return {"sector_id": sector_id, "items": [s.model_dump(mode="json") for s in items], "total": len(items)}


@router.get("/markets/{market_id}", summary="Get market aggregation by market_id")
async def get_market_aggregation(
    request: Request,
    market_id: str,
    timeframe: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_market(market_id.strip())
    if scope != DataAccessScope.PERSONAL:
        items = [m for m in items if m.data_classification.value != "PERSONAL_RESTRICTED"]
    if timeframe:
        items = [m for m in items if m.timeframe == timeframe.strip().lower()]
    if not items:
        raise IFIException(
            status_code=404,
            error_code="MARKET_AGGREGATION_NOT_FOUND",
            message=f"No market aggregation found for market {market_id}",
        )
    return {"market": market_id.upper(), "items": [m.model_dump(mode="json") for m in items], "total": len(items)}


@router.get("/coverage", summary="Get sector classification and data coverage metrics")
async def get_aggregation_coverage(
    request: Request,
    market: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    markets = svc.engine.list_markets()
    if scope != DataAccessScope.PERSONAL:
        markets = [m for m in markets if m.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        markets = [m for m in markets if m.market == market.strip().upper()]
    return {
        "items": [
            {
                "market": m.market,
                "timeframe": m.timeframe,
                "status": m.status.value,
                "expected_instrument_count": m.expected_instrument_count,
                "classified_instrument_count": m.classified_instrument_count,
                "eligible_instrument_count": m.eligible_instrument_count,
                "missing_instrument_count": m.missing_instrument_count,
                "stale_instrument_count": m.stale_instrument_count,
                "invalid_instrument_count": m.invalid_instrument_count,
                "unsupported_instrument_count": m.unsupported_instrument_count,
                "classification_coverage": m.classification_coverage,
                "data_coverage": m.data_coverage,
                "last_aggregated_at": m.aggregated_at.isoformat(),
            }
            for m in markets
        ],
        "total": len(markets),
    }


@router.get("/history", summary="Get historical market aggregations")
async def get_aggregation_history(
    request: Request,
    market: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_history()
    if scope != DataAccessScope.PERSONAL:
        items = [m for m in items if m.data_classification.value != "PERSONAL_RESTRICTED"]
    if market:
        items = [m for m in items if m.market == market.strip().upper()]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [m.model_dump(mode="json") for m in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }
