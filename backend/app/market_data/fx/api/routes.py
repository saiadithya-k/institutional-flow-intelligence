"""FastAPI routes for Frankfurter FX reference data, sync, and conversion."""

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import IFIException
from app.database.session import get_db_session
from app.market_data.fx.conversion import (
    FxConversionResult,
    FxConversionService,
    FxRateNotFoundError,
)
from app.market_data.fx.ingestion import FxEventPublisher, FxIngestionService
from app.market_data.fx.repository import FxRepository
from app.market_data.fx.schemas import (
    FxConvertRequest,
    FxCurrencyResponse,
    FxRateHistoryResponse,
    FxReferenceRateResponse,
    FxSyncRequest,
    FxSyncRunListResponse,
    FxSyncRunResponse,
)
from app.market_data.instruments.service import ResourceNotFoundError
from app.market_data.providers.frankfurter.constants import FxSourceMode
from app.market_data.providers.frankfurter.provider import FrankfurterProvider
from app.market_data.providers.frankfurter.validators import (
    FxValidationError,
    normalize_currency_code,
)
from app.market_data.providers.registry import ProviderUnavailableError

router = APIRouter(prefix="/fx", tags=["FX Reference Data"])


def _get_frankfurter(request: Request) -> FrankfurterProvider:
    provider = getattr(request.app.state, "frankfurter_provider", None)
    if provider is None:
        raise ProviderUnavailableError("Frankfurter provider is not initialized.")
    return provider


def _require_frankfurter_enabled(request: Request) -> FrankfurterProvider:
    settings: Settings = request.app.state.settings
    provider = _get_frankfurter(request)
    if not settings.FRANKFURTER_ENABLED:
        raise ProviderUnavailableError(
            "Frankfurter FX provider is disabled (FRANKFURTER_ENABLED=false).",
            details={"provider_code": provider.provider_code},
        )
    return provider


def _validate_currency(code: str) -> str:
    try:
        return normalize_currency_code(code)
    except FxValidationError as exc:
        raise IFIException(
            message=str(exc),
            status_code=422,
            error_code="invalid_currency_code",
        ) from exc


@router.get(
    "/currencies",
    response_model=list[FxCurrencyResponse],
    summary="List stored FX currencies from catalogue",
)
async def list_currencies(
    session: AsyncSession = Depends(get_db_session),
) -> list[FxCurrencyResponse]:
    repo = FxRepository(session)
    rows = await repo.list_currencies()
    return [FxCurrencyResponse.model_validate(r) for r in rows]


@router.get(
    "/providers",
    summary="List Frankfurter reference-data capabilities and upstream source providers",
)
async def list_fx_providers(
    request: Request,
    include_upstream: bool = Query(default=False),
) -> dict[str, Any]:
    provider = _get_frankfurter(request)
    result: dict[str, Any] = {"registered_provider": provider.capabilities()}
    if include_upstream:
        enabled_provider = _require_frankfurter_enabled(request)
        upstream = await enabled_provider.get_providers()
        result["upstream_providers"] = [p.model_dump() for p in upstream]
    return result


@router.get(
    "/coverage",
    summary="Retrieve Frankfurter API date coverage metadata",
)
async def get_coverage(request: Request) -> dict[str, Any]:
    provider = _require_frankfurter_enabled(request)
    cov = await provider.get_coverage()
    return cov.model_dump()


@router.get(
    "/rates/latest",
    response_model=list[FxReferenceRateResponse],
    summary="Retrieve latest stored daily FX reference rates for a base currency",
)
async def get_latest_rates(
    base_currency: str = Query(default="USD"),
    quotes: str | None = Query(default=None, description="Comma-separated quote currencies"),
    source_mode: FxSourceMode = Query(default=FxSourceMode.FRANKFURTER_BLENDED),
    session: AsyncSession = Depends(get_db_session),
) -> list[FxReferenceRateResponse]:
    base = _validate_currency(base_currency)
    quote_list = (
        [_validate_currency(q) for q in quotes.split(",") if q.strip()]
        if quotes
        else ["INR", "EUR", "GBP", "JPY", "CHF", "SGD"]
    )
    repo = FxRepository(session)
    results: list[FxReferenceRateResponse] = []
    for q in quote_list:
        if q == base:
            continue
        row = await repo.get_latest_rate(
            base_currency=base, quote_currency=q, source_mode=source_mode
        )
        if row is not None:
            results.append(FxReferenceRateResponse.model_validate(row))
    return results


@router.get(
    "/rates/history",
    response_model=FxRateHistoryResponse,
    summary="Query historical daily FX reference rates",
)
async def get_rate_history(
    base_currency: str = Query(default="USD"),
    quote_currency: str | None = Query(default=None),
    source_mode: FxSourceMode | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=1000),
    session: AsyncSession = Depends(get_db_session),
) -> FxRateHistoryResponse:
    if from_date and to_date and from_date > to_date:
        raise IFIException(
            message="from_date must be <= to_date.",
            status_code=422,
            error_code="invalid_date_range",
        )
    base = _validate_currency(base_currency)
    quote = _validate_currency(quote_currency) if quote_currency else None
    repo = FxRepository(session)
    rows, total = await repo.list_history(
        base_currency=base,
        quote_currency=quote,
        source_mode=source_mode,
        from_date=from_date,
        to_date=to_date,
        page=page,
        page_size=page_size,
    )
    return FxRateHistoryResponse(
        items=[FxReferenceRateResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/rates/{base_currency}/{quote_currency}",
    response_model=FxReferenceRateResponse,
    summary="Retrieve latest or as-of daily reference rate for a currency pair",
)
async def get_pair_rate(
    base_currency: str,
    quote_currency: str,
    as_of_date: date | None = Query(default=None),
    source_mode: FxSourceMode = Query(default=FxSourceMode.FRANKFURTER_BLENDED),
    session: AsyncSession = Depends(get_db_session),
) -> FxReferenceRateResponse:
    base = _validate_currency(base_currency)
    quote = _validate_currency(quote_currency)
    repo = FxRepository(session)
    row = (
        await repo.get_rate_as_of(
            base_currency=base,
            quote_currency=quote,
            as_of_date=as_of_date,
            source_mode=source_mode,
        )
        if as_of_date
        else await repo.get_latest_rate(
            base_currency=base,
            quote_currency=quote,
            source_mode=source_mode,
        )
    )
    if row is None:
        raise FxRateNotFoundError(base, quote, as_of_date or date.today())
    return FxReferenceRateResponse.model_validate(row)


@router.get(
    "/sync-runs",
    response_model=FxSyncRunListResponse,
    summary="List FX synchronization runs",
)
async def list_sync_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> FxSyncRunListResponse:
    repo = FxRepository(session)
    rows, total = await repo.list_sync_runs(page=page, page_size=page_size)
    return FxSyncRunListResponse(
        items=[FxSyncRunResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/sync-runs/{run_id}",
    response_model=FxSyncRunResponse,
    summary="Retrieve details of an FX synchronization run",
)
async def get_sync_run(
    run_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> FxSyncRunResponse:
    repo = FxRepository(session)
    run = await repo.get_sync_run(run_id)
    if run is None:
        raise ResourceNotFoundError("FxSyncRun", run_id)
    return FxSyncRunResponse.model_validate(run)


@router.post(
    "/sync",
    response_model=FxSyncRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Synchronize Frankfurter currency catalogue and historical FX reference rates",
)
async def trigger_fx_sync(
    payload: FxSyncRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> FxSyncRunResponse:
    provider = _require_frankfurter_enabled(request)
    if payload.from_date and payload.to_date and payload.from_date > payload.to_date:
        raise IFIException(
            message="from_date must be <= to_date.",
            status_code=422,
            error_code="invalid_date_range",
        )
    redis_client = getattr(request.app.state, "redis_client", None)
    policy_service = getattr(request.app.state, "data_access_policy_service", None)
    publisher = (
        FxEventPublisher(redis_client, policy_service=policy_service)
        if redis_client is not None
        else None
    )
    service = FxIngestionService(
        session=session,
        provider=provider,
        settings=request.app.state.settings,
        event_publisher=publisher,
        policy_service=policy_service,
    )
    if payload.refresh_currencies:
        await service.refresh_currencies()
    try:
        run = await service.sync_historical_rates(
            base_currency=payload.base_currency,
            quote_currencies=payload.quote_currencies,
            from_date=payload.from_date,
            to_date=payload.to_date,
            source_provider=payload.source_provider,
            expand_providers=payload.expand_providers,
        )
    except FxValidationError as exc:
        raise IFIException(
            message=str(exc), status_code=422, error_code="invalid_fx_request"
        ) from exc
    return FxSyncRunResponse.model_validate(run)


@router.post(
    "/convert",
    response_model=FxConversionResult,
    summary="Convert an amount using stored daily FX reference rates",
)
async def convert_currency(
    payload: FxConvertRequest,
    session: AsyncSession = Depends(get_db_session),
) -> FxConversionResult:
    service = FxConversionService(session)
    try:
        return await service.convert(
            amount=payload.amount,
            from_currency=payload.from_currency,
            to_currency=payload.to_currency,
            as_of_date=payload.as_of_date,
            source_mode=payload.source_mode,
            allow_derived_inverse=payload.allow_derived_inverse,
        )
    except FxValidationError as exc:
        raise IFIException(
            message=str(exc), status_code=422, error_code="invalid_currency_code"
        ) from exc

