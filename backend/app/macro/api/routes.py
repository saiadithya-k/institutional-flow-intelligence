"""FastAPI routes for FRED macroeconomic series, observations, derived metrics, and sync."""

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import IFIException
from app.database.session import get_db_session
from app.macro.derived import DerivedMetricPoint, MacroDerivedMetricsService
from app.macro.ingestion import MacroEventPublisher, MacroIngestionService
from app.macro.repository import MacroRepository
from app.macro.schemas import (
    MacroObservationListResponse,
    MacroObservationResponse,
    MacroRevisionResponse,
    MacroSeriesResponse,
    MacroSyncRequest,
    MacroSyncRunListResponse,
    MacroSyncRunResponse,
)
from app.macro.validators import MacroValidationError, normalize_series_id
from app.market_data.providers.fred.client import FredConfigurationError
from app.market_data.providers.fred.constants import CURATED_FRED_SERIES
from app.market_data.providers.fred.provider import FredProvider
from app.market_data.providers.fred.schemas import FredReleaseItem, FredSeriesMetadata
from app.market_data.providers.registry import ProviderUnavailableError

router = APIRouter(prefix="/macro", tags=["Macroeconomic Data"])


def _get_fred(request: Request) -> FredProvider:
    provider = getattr(request.app.state, "fred_provider", None)
    if provider is None:
        raise ProviderUnavailableError("FRED provider is not initialized.")
    return provider


def _require_fred_ready(request: Request) -> FredProvider:
    settings: Settings = request.app.state.settings
    provider = _get_fred(request)
    if not settings.FRED_ENABLED:
        raise ProviderUnavailableError(
            "FRED provider is disabled (FRED_ENABLED=false).",
            details={"provider_code": provider.provider_code},
        )
    if not provider.client.has_api_key:
        raise FredConfigurationError("FRED_API_KEY is not configured.")
    return provider


def _validate_series(series_id: str) -> str:
    try:
        return normalize_series_id(series_id)
    except MacroValidationError as exc:
        raise IFIException(
            message=str(exc), status_code=422, error_code="invalid_series_id"
        ) from exc


@router.get("/providers", summary="List macroeconomic provider capabilities")
async def list_macro_providers(request: Request) -> dict[str, Any]:
    provider = _get_fred(request)
    return {
        "registered_provider": provider.capabilities(),
        "curated_catalogue": CURATED_FRED_SERIES,
    }


@router.get("/health", summary="FRED macroeconomic provider health")
async def macro_health(request: Request) -> dict[str, Any]:
    provider = _get_fred(request)
    return await provider.health_check()


@router.get(
    "/series",
    response_model=list[MacroSeriesResponse],
    summary="List stored macroeconomic series",
)
async def list_series(
    active_only: bool = Query(default=True),
    session: AsyncSession = Depends(get_db_session),
) -> list[MacroSeriesResponse]:
    repo = MacroRepository(session)
    rows = await repo.list_series(active_only=active_only)
    return [MacroSeriesResponse.model_validate(r) for r in rows]


@router.get(
    "/series/search",
    response_model=list[FredSeriesMetadata],
    summary="Search FRED series catalogue via official API",
)
async def search_series(
    request: Request,
    q: str = Query(..., min_length=1, max_length=128),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[FredSeriesMetadata]:
    provider = _require_fred_ready(request)
    return await provider.search_series(search_text=q, limit=limit, offset=offset)


@router.get(
    "/series/{series_id}",
    response_model=MacroSeriesResponse,
    summary="Retrieve stored metadata for a macroeconomic series",
)
async def get_series(
    series_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> MacroSeriesResponse:
    sid = _validate_series(series_id)
    repo = MacroRepository(session)
    series = await repo.get_series(sid)
    if series is None:
        raise IFIException(
            message=f"Macro series '{sid}' not found in catalogue.",
            status_code=404,
            error_code="macro_series_not_found",
        )
    return MacroSeriesResponse.model_validate(series)


@router.get(
    "/series/{series_id}/observations",
    response_model=MacroObservationListResponse,
    summary="Query stored observations for a macroeconomic series",
)
async def get_series_observations(
    series_id: str,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=200, ge=1, le=1000),
    session: AsyncSession = Depends(get_db_session),
) -> MacroObservationListResponse:
    if start_date and end_date and start_date > end_date:
        raise IFIException(
            message="start_date must be <= end_date.",
            status_code=422,
            error_code="invalid_date_range",
        )
    sid = _validate_series(series_id)
    repo = MacroRepository(session)
    rows, total = await repo.list_observations(
        series_id=sid,
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
    )
    return MacroObservationListResponse(
        items=[MacroObservationResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/series/{series_id}/latest",
    response_model=MacroObservationResponse,
    summary="Retrieve the latest non-missing observation for a series",
)
async def get_series_latest(
    series_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> MacroObservationResponse:
    sid = _validate_series(series_id)
    repo = MacroRepository(session)
    obs = await repo.get_latest_observation(sid, include_missing=False)
    if obs is None:
        raise IFIException(
            message=f"No observations found for macro series '{sid}'.",
            status_code=404,
            error_code="macro_observation_not_found",
        )
    return MacroObservationResponse.model_validate(obs)


@router.get(
    "/series/{series_id}/vintages",
    summary="Retrieve revision audit trail and optional upstream FRED vintage dates",
)
async def get_series_vintages(
    series_id: str,
    request: Request,
    include_upstream: bool = Query(default=False),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    sid = _validate_series(series_id)
    repo = MacroRepository(session)
    revisions = await repo.list_revisions(series_id=sid)
    result: dict[str, Any] = {
        "series_id": sid,
        "revisions": [MacroRevisionResponse.model_validate(r).model_dump() for r in revisions],
    }
    if include_upstream:
        provider = _require_fred_ready(request)
        dates = await provider.get_vintage_dates(series_id=sid)
        result["upstream_vintage_dates"] = [d.isoformat() for d in dates]
    return result


@router.get(
    "/releases",
    response_model=list[FredReleaseItem],
    summary="List FRED economic releases",
)
async def list_releases(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[FredReleaseItem]:
    provider = _require_fred_ready(request)
    return await provider.get_releases(limit=limit, offset=offset)


@router.get(
    "/derived-metrics",
    summary="Compute derived macroeconomic indicators from stored raw observations",
)
async def get_derived_metrics(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, list[DerivedMetricPoint]]:
    if start_date and end_date and start_date > end_date:
        raise IFIException(
            message="start_date must be <= end_date.",
            status_code=422,
            error_code="invalid_date_range",
        )
    service = MacroDerivedMetricsService(session)
    return await service.compute_all(start_date=start_date, end_date=end_date)


@router.get(
    "/sync-runs",
    response_model=MacroSyncRunListResponse,
    summary="List macroeconomic synchronization runs",
)
async def list_sync_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> MacroSyncRunListResponse:
    repo = MacroRepository(session)
    rows, total = await repo.list_sync_runs(page=page, page_size=page_size)
    return MacroSyncRunListResponse(
        items=[MacroSyncRunResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/sync",
    response_model=MacroSyncRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Synchronize configured or requested FRED series",
)
async def sync_macro_series(
    payload: MacroSyncRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> MacroSyncRunResponse:
    provider = _require_fred_ready(request)
    if payload.start_date and payload.end_date and payload.start_date > payload.end_date:
        raise IFIException(
            message="start_date must be <= end_date.",
            status_code=422,
            error_code="invalid_date_range",
        )
    redis_client = getattr(request.app.state, "redis_client", None)
    policy_service = getattr(request.app.state, "data_access_policy_service", None)
    publisher = (
        MacroEventPublisher(redis_client, policy_service=policy_service)
        if redis_client is not None
        else None
    )
    service = MacroIngestionService(
        session=session,
        provider=provider,
        settings=request.app.state.settings,
        event_publisher=publisher,
        policy_service=policy_service,
    )
    run = await service.sync_series(
        series_ids=payload.series_ids,
        start_date=payload.start_date,
        end_date=payload.end_date,
        incremental=payload.incremental,
    )
    return MacroSyncRunResponse.model_validate(run)


@router.post(
    "/series/{series_id}/sync",
    response_model=MacroSyncRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Synchronize a single FRED series",
)
async def sync_single_series(
    series_id: str,
    request: Request,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    incremental: bool = Query(default=True),
    session: AsyncSession = Depends(get_db_session),
) -> MacroSyncRunResponse:
    provider = _require_fred_ready(request)
    sid = _validate_series(series_id)
    redis_client = getattr(request.app.state, "redis_client", None)
    policy_service = getattr(request.app.state, "data_access_policy_service", None)
    publisher = (
        MacroEventPublisher(redis_client, policy_service=policy_service)
        if redis_client is not None
        else None
    )
    service = MacroIngestionService(
        session=session,
        provider=provider,
        settings=request.app.state.settings,
        event_publisher=publisher,
        policy_service=policy_service,
    )
    run = await service.sync_series(
        series_ids=[sid],
        start_date=start_date,
        end_date=end_date,
        incremental=incremental,
    )
    return MacroSyncRunResponse.model_validate(run)

