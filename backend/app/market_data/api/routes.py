"""FastAPI routes for the Instrument Master and Discovery API."""

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.market_data.domain.enums import AssetClass, InstrumentStatus, Market
from app.market_data.instruments.discovery import InstrumentDiscoveryService
from app.market_data.instruments.schemas import (
    DiscoveryRunCreateRequest,
    DiscoveryRunListResponse,
    DiscoveryRunResponse,
    ExchangeResponse,
    InstrumentListResponse,
    InstrumentResponse,
    MarketInfoResponse,
)
from app.market_data.instruments.service import InstrumentQueryService
from app.market_data.providers.contracts import ProviderCapability
from app.market_data.providers.registry import ProviderRegistry, get_provider_registry

router = APIRouter(prefix="/instruments", tags=["Instruments"])


def _resolve_provider_registry(request: Request) -> ProviderRegistry:
    return getattr(request.app.state, "provider_registry", None) or get_provider_registry()


@router.get(
    "",
    response_model=InstrumentListResponse,
    summary="List instruments with pagination, filtering, and search",
)
async def list_instruments(
    market: Market | None = Query(default=None),
    exchange: str | None = Query(default=None, min_length=1, max_length=32),
    asset_class: AssetClass | None = Query(default=None),
    instrument_status: InstrumentStatus | None = Query(default=None, alias="status"),
    currency: str | None = Query(default=None, min_length=1, max_length=16),
    search: str | None = Query(default=None, min_length=1, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    session: AsyncSession = Depends(get_db_session),
) -> InstrumentListResponse:
    """List normalized instruments ordered deterministically by ID."""
    service = InstrumentQueryService(session)
    items, total = await service.list_instruments(
        market=market,
        exchange=exchange,
        asset_class=asset_class,
        status=instrument_status.value if instrument_status else None,
        currency=currency,
        search=search,
        page=page,
        page_size=page_size,
    )
    return InstrumentListResponse(
        items=[InstrumentResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/exchanges",
    response_model=list[ExchangeResponse],
    summary="List supported exchanges",
)
async def list_exchanges(
    market: Market | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> list[ExchangeResponse]:
    """List supported exchange metadata, optionally filtered by market."""
    service = InstrumentQueryService(session)
    return service.list_exchanges(market=market)


@router.get(
    "/markets",
    response_model=list[MarketInfoResponse],
    summary="List supported markets and asset classes",
)
async def list_markets(
    session: AsyncSession = Depends(get_db_session),
) -> list[MarketInfoResponse]:
    """List supported markets, exchanges, and asset classes."""
    service = InstrumentQueryService(session)
    return service.list_markets()


@router.get(
    "/providers",
    response_model=list[ProviderCapability],
    summary="List registered market data providers and capabilities",
)
async def list_providers(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> list[ProviderCapability]:
    """List registered providers without exposing secrets or API keys."""
    service = InstrumentQueryService(
        session,
        provider_registry=_resolve_provider_registry(request),
    )
    return service.list_providers()


@router.get(
    "/discovery-runs",
    response_model=DiscoveryRunListResponse,
    summary="List historical instrument discovery runs",
)
async def list_discovery_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> DiscoveryRunListResponse:
    """List historical instrument discovery runs with pagination."""
    service = InstrumentQueryService(session)
    items, total = await service.list_discovery_runs(page=page, page_size=page_size)
    return DiscoveryRunListResponse(
        items=[DiscoveryRunResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/discovery-runs/{run_id}",
    response_model=DiscoveryRunResponse,
    summary="Retrieve discovery run details and statistics",
)
async def get_discovery_run(
    run_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> DiscoveryRunResponse:
    """Retrieve a single instrument discovery run by ID."""
    service = InstrumentQueryService(session)
    run = await service.get_discovery_run(run_id)
    return DiscoveryRunResponse.model_validate(run)


@router.post(
    "/discovery-runs",
    response_model=DiscoveryRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Initiate instrument discovery via a registered provider",
)
async def create_discovery_run(
    payload: DiscoveryRunCreateRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> DiscoveryRunResponse:
    """Initiate discovery through a registered provider for an exchange."""
    discovery = InstrumentDiscoveryService(
        session=session,
        settings=request.app.state.settings,
        provider_registry=_resolve_provider_registry(request),
    )
    run = await discovery.run_discovery(
        provider_code=payload.provider_code,
        exchange_code=payload.exchange_code,
        page_size=payload.page_size,
    )
    return DiscoveryRunResponse.model_validate(run)


@router.get(
    "/{instrument_id}",
    response_model=InstrumentResponse,
    summary="Retrieve an instrument and its exchange metadata",
)
async def get_instrument(
    instrument_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> InstrumentResponse:
    """Retrieve a single instrument by internal ID."""
    service = InstrumentQueryService(session)
    instrument = await service.get_instrument(instrument_id)
    return InstrumentResponse.model_validate(instrument)

