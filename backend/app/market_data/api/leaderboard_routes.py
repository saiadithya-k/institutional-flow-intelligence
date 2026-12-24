"""Read-only API routes for M2.3.7 Institutional Flow Leaderboards."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import enforce_shared_pipeline_access
from app.market_data.leaderboards.engine import validate_filter_combination
from app.market_data.leaderboards.service import LeaderboardRankingService

router = APIRouter(prefix="/market-flow/leaderboards", tags=["Flow Leaderboards & Rankings"])


def _get_service(request: Request) -> LeaderboardRankingService:
    svc = getattr(request.app.state, "leaderboard_service", None)
    if svc is None:
        svc = LeaderboardRankingService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
        )
        request.app.state.leaderboard_service = svc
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


def _validate_filters(market: str | None, exchange: str | None, top_n: int, svc: LeaderboardRankingService) -> None:
    try:
        validate_filter_combination(
            market=market,
            exchange=exchange,
            top_n=top_n,
            policy=svc.engine.policy,
        )
    except ValueError as exc:
        raise IFIException(
            status_code=422,
            error_code="INVALID_LEADERBOARD_FILTER",
            message=str(exc),
        ) from exc


@router.get("/health", summary="Leaderboard & Ranking Engine health and metrics")
async def get_leaderboards_health(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    return {
        "status": "healthy",
        "calculation_version": svc.engine.policy.calculation_version,
        "allowed_top_n": list(svc.engine.policy.allowed_top_n),
        "metrics": svc.metrics().model_dump(mode="json"),
    }


@router.get("", summary="List leaderboard snapshots with filtering and pagination")
async def list_leaderboards(
    request: Request,
    category: str | None = Query(default=None),
    market: str | None = Query(default=None),
    exchange: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    top_n: int = Query(default=20),
    provider: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    _enforce_scope(request, provider, scope)
    svc = _get_service(request)
    _validate_filters(market, exchange, top_n, svc)
    items = svc.engine.list_snapshots()
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    if category:
        items = [s for s in items if s.category == category.strip().upper()]
    if market:
        items = [s for s in items if s.market == market.strip().upper()]
    if timeframe:
        items = [s for s in items if s.timeframe == timeframe.strip().lower()]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [s.model_dump(mode="json") for s in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/companies", summary="List company leaderboard snapshots")
async def list_company_leaderboards(
    request: Request,
    category: str | None = Query(default=None),
    market: str | None = Query(default=None),
    exchange: str | None = Query(default=None),
    sector: str | None = Query(default=None),
    asset_class: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    top_n: int = Query(default=20),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    svc = _get_service(request)
    _validate_filters(market, exchange, top_n, svc)
    items = [s for s in svc.engine.list_snapshots() if s.entity_type == "COMPANY"]
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    if category:
        items = [s for s in items if s.category == category.strip().upper()]
    if market:
        items = [s for s in items if s.market == market.strip().upper()]
    if timeframe:
        items = [s for s in items if s.timeframe == timeframe.strip().lower()]
    if sector or asset_class or exchange:
        filtered = []
        for s in items:
            ents = s.entries
            if exchange:
                ents = [e for e in ents if (e.exchange or "").upper() == exchange.strip().upper()]
            if sector:
                ents = [e for e in ents if (e.sector_id or "") == sector.strip()]
            if asset_class:
                ents = [e for e in ents if (e.asset_class or "").upper() == asset_class.strip().upper()]
            filtered.append(s.model_copy(update={"entries": ents[:top_n]}))
        items = filtered
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [s.model_dump(mode="json") for s in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/sectors", summary="List sector leaderboard snapshots")
async def list_sector_leaderboards(
    request: Request,
    category: str | None = Query(default=None),
    market: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    top_n: int = Query(default=20),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    svc = _get_service(request)
    _validate_filters(market, None, top_n, svc)
    items = [s for s in svc.engine.list_snapshots() if s.entity_type == "SECTOR"]
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    if category:
        items = [s for s in items if s.category == category.strip().upper()]
    if market:
        items = [s for s in items if s.market == market.strip().upper()]
    if timeframe:
        items = [s for s in items if s.timeframe == timeframe.strip().lower()]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [s.model_dump(mode="json") for s in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/markets", summary="Normalized all-market overview preserving market & currency separation")
async def get_all_market_overview(
    request: Request,
    timeframe: str = Query(default="1h"),
    top_n: int = Query(default=10),
) -> dict[str, Any]:
    svc = _get_service(request)
    _validate_filters(None, None, top_n, svc)
    agg_svc = getattr(request.app.state, "aggregation_service", None)
    markets = agg_svc.engine.list_markets() if agg_svc is not None else []
    company_snaps = [s for s in svc.engine.list_snapshots() if s.entity_type == "COMPANY"]
    overview = svc.engine.build_all_market_overview(
        market_aggregations=markets,
        company_snapshots=company_snaps,
        evaluation_cutoff=datetime.now(timezone.utc),
        timeframe=timeframe.strip().lower(),
        top_n=top_n,
    )
    return overview.model_dump(mode="json")


@router.get("/coverage", summary="Get leaderboard eligibility and coverage summary")
async def get_leaderboard_coverage(
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.list_snapshots()
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    return {
        "items": [
            {
                "leaderboard_id": s.leaderboard_id,
                "category": s.category,
                "market": s.market,
                "status": s.status.value,
                "total_candidates": s.total_candidates,
                "eligible_candidates": s.eligible_candidates,
                "excluded_candidates_count": s.excluded_candidates_count,
                "avg_confidence": s.avg_confidence,
                "avg_coverage": s.avg_coverage,
            }
            for s in items
        ],
        "total": len(items),
    }


@router.get("/{leaderboard_id}", summary="Get a specific leaderboard snapshot")
async def get_leaderboard_by_id(
    request: Request,
    leaderboard_id: str,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    svc = _get_service(request)
    snap = svc.engine.get_snapshot(leaderboard_id.strip())
    if snap is None or (
        scope != DataAccessScope.PERSONAL and snap.data_classification.value == "PERSONAL_RESTRICTED"
    ):
        raise IFIException(
            status_code=404,
            error_code="LEADERBOARD_NOT_FOUND",
            message=f"Leaderboard {leaderboard_id} not found",
        )
    return snap.model_dump(mode="json")


@router.get("/{leaderboard_id}/history", summary="Get historical snapshots for a leaderboard")
async def get_leaderboard_history(
    request: Request,
    leaderboard_id: str,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = svc.engine.get_snapshot_history(leaderboard_id.strip())
    if scope != DataAccessScope.PERSONAL:
        items = [s for s in items if s.data_classification.value != "PERSONAL_RESTRICTED"]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "leaderboard_id": leaderboard_id,
        "items": [s.model_dump(mode="json") for s in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }
