"""FastAPI routes for SEC EDGAR companies, filings, XBRL facts, and ownership disclosures."""

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import IFIException
from app.database.session import get_db_session
from app.market_data.providers.registry import ProviderUnavailableError
from app.market_data.providers.sec_edgar.client import SecEdgarConfigurationError
from app.market_data.providers.sec_edgar.provider import SecEdgarProvider
from app.market_data.providers.sec_edgar.validators import (
    SecValidationError,
    normalize_cik,
    validate_accession_number,
)
from app.sec_edgar.ingestion import SecEventPublisher, SecIngestionService
from app.sec_edgar.models import (
    Sec13FHolding,
    SecCompany,
    SecFiling,
    SecFilingDocument,
    SecFilingIngestionRun,
    SecInsiderTransaction,
    SecOwnershipDisclosure,
    SecXbrlFact,
)
from app.sec_edgar.ownership import (
    Manager13FRankItem,
    Position13FChangeItem,
    SecOwnershipAnalyticsService,
)
from app.sec_edgar.schemas import (
    Sec13FHoldingResponse,
    SecCompanyResponse,
    SecCompanySyncRequest,
    SecFilingDocumentResponse,
    SecFilingResponse,
    SecFilingsSyncRequest,
    SecInsiderTransactionResponse,
    SecOwnershipDisclosureResponse,
    SecOwnershipSyncRequest,
    SecSyncRunResponse,
    SecXbrlFactResponse,
)

router = APIRouter(prefix="/sec", tags=["SEC EDGAR"])


def _get_sec(request: Request) -> SecEdgarProvider:
    provider = getattr(request.app.state, "sec_edgar_provider", None)
    if provider is None:
        raise ProviderUnavailableError("SEC EDGAR provider is not initialized.")
    return provider


def _require_sec_ready(request: Request) -> SecEdgarProvider:
    settings: Settings = request.app.state.settings
    provider = _get_sec(request)
    if not settings.SEC_EDGAR_ENABLED:
        raise ProviderUnavailableError(
            "SEC EDGAR provider is disabled (SEC_EDGAR_ENABLED=false).",
            details={"provider_code": provider.provider_code},
        )
    if not provider.client.has_valid_user_agent:
        raise SecEdgarConfigurationError(
            "SEC_EDGAR_USER_AGENT and SEC_EDGAR_CONTACT_EMAIL must be configured."
        )
    return provider


def _cik(raw: str) -> str:
    try:
        return normalize_cik(raw)
    except SecValidationError as exc:
        raise IFIException(message=str(exc), status_code=422, error_code="invalid_cik") from exc


def _acc(raw: str) -> str:
    try:
        return validate_accession_number(raw)
    except SecValidationError as exc:
        raise IFIException(
            message=str(exc), status_code=422, error_code="invalid_accession_number"
        ) from exc


@router.get("/health", summary="SEC EDGAR provider health")
async def sec_health(request: Request) -> dict[str, Any]:
    return await _get_sec(request).health_check()


@router.get("/providers", summary="SEC EDGAR provider capabilities")
async def sec_providers(request: Request) -> dict[str, Any]:
    return {"registered_provider": _get_sec(request).capabilities()}


@router.get("/companies", summary="List stored SEC companies")
async def list_companies(
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    stmt = select(SecCompany)
    if search:
        stmt = stmt.where(SecCompany.company_name.ilike(f"%{search.strip()}%"))
    total = int((await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = list(
        (
            await session.execute(
                stmt.order_by(SecCompany.cik.asc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [SecCompanyResponse.model_validate(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/companies/{cik}", response_model=SecCompanyResponse, summary="Get SEC company by CIK")
async def get_company(
    cik: str, session: AsyncSession = Depends(get_db_session)
) -> SecCompanyResponse:
    norm = _cik(cik)
    row = await session.get(SecCompany, norm)
    if row is None:
        raise IFIException(
            message=f"SEC company CIK {norm} not found.",
            status_code=404,
            error_code="sec_company_not_found",
        )
    return SecCompanyResponse.model_validate(row)


@router.get("/companies/{cik}/filings", summary="List stored filings for a CIK")
async def get_company_filings(
    cik: str,
    form_type: str | None = Query(default=None),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if start_date and end_date and start_date > end_date:
        raise IFIException(message="start_date must be <= end_date.", status_code=422, error_code="invalid_date_range")
    norm = _cik(cik)
    stmt = select(SecFiling).where(SecFiling.cik == norm)
    if form_type:
        stmt = stmt.where(SecFiling.form_type == form_type.strip().upper())
    if start_date:
        stmt = stmt.where(SecFiling.filing_date >= start_date)
    if end_date:
        stmt = stmt.where(SecFiling.filing_date <= end_date)
    total = int((await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = list(
        (
            await session.execute(
                stmt.order_by(desc(SecFiling.filing_date))
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [SecFilingResponse.model_validate(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/filings/{accession_number}", response_model=SecFilingResponse, summary="Get filing by accession number")
async def get_filing(
    accession_number: str, session: AsyncSession = Depends(get_db_session)
) -> SecFilingResponse:
    acc = _acc(accession_number)
    row = await session.get(SecFiling, acc)
    if row is None:
        raise IFIException(message=f"Filing {acc} not found.", status_code=404, error_code="sec_filing_not_found")
    return SecFilingResponse.model_validate(row)


@router.get(
    "/filings/{accession_number}/documents",
    response_model=list[SecFilingDocumentResponse],
    summary="List extracted documents for a filing",
)
async def get_filing_documents(
    accession_number: str, session: AsyncSession = Depends(get_db_session)
) -> list[SecFilingDocumentResponse]:
    acc = _acc(accession_number)
    rows = list(
        (
            await session.execute(
                select(SecFilingDocument).where(SecFilingDocument.accession_number == acc)
            )
        )
        .scalars()
        .all()
    )
    return [SecFilingDocumentResponse.model_validate(r) for r in rows]


@router.get("/companies/{cik}/facts", summary="List XBRL facts for a CIK")
async def get_company_facts(
    cik: str,
    taxonomy: str | None = Query(default=None),
    concept: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    norm = _cik(cik)
    stmt = select(SecXbrlFact).where(SecXbrlFact.cik == norm)
    if taxonomy:
        stmt = stmt.where(SecXbrlFact.taxonomy == taxonomy.strip())
    if concept:
        stmt = stmt.where(SecXbrlFact.concept == concept.strip())
    total = int((await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = list(
        (
            await session.execute(
                stmt.order_by(desc(SecXbrlFact.filed_date))
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [SecXbrlFactResponse.model_validate(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get(
    "/companies/{cik}/facts/{taxonomy}/{concept}",
    response_model=list[SecXbrlFactResponse],
    summary="Get XBRL facts for a specific taxonomy & concept",
)
async def get_company_concept_facts(
    cik: str,
    taxonomy: str,
    concept: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[SecXbrlFactResponse]:
    norm = _cik(cik)
    rows = list(
        (
            await session.execute(
                select(SecXbrlFact)
                .where(
                    SecXbrlFact.cik == norm,
                    SecXbrlFact.taxonomy == taxonomy,
                    SecXbrlFact.concept == concept,
                )
                .order_by(desc(SecXbrlFact.end_date), desc(SecXbrlFact.filed_date))
            )
        )
        .scalars()
        .all()
    )
    return [SecXbrlFactResponse.model_validate(r) for r in rows]


@router.get(
    "/ownership/13f/managers",
    response_model=list[Manager13FRankItem],
    summary="Rank 13F institutional managers by reported holdings value",
)
async def rank_13f_managers(
    report_period: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> list[Manager13FRankItem]:
    return await SecOwnershipAnalyticsService(session).rank_13f_managers(
        report_period=report_period, limit=limit
    )


@router.get("/ownership/13f/holdings", summary="List periodic 13F disclosed holdings")
async def list_13f_holdings(
    manager_cik: str | None = Query(default=None),
    cusip: str | None = Query(default=None),
    report_period: date | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    stmt = select(Sec13FHolding)
    if manager_cik:
        stmt = stmt.where(Sec13FHolding.manager_cik == _cik(manager_cik))
    if cusip:
        stmt = stmt.where(Sec13FHolding.cusip == cusip.strip().upper())
    if report_period:
        stmt = stmt.where(Sec13FHolding.report_period == report_period)
    total = int((await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = list(
        (
            await session.execute(
                stmt.order_by(desc(Sec13FHolding.value_reported))
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [Sec13FHoldingResponse.model_validate(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get(
    "/ownership/13f/changes",
    response_model=list[Position13FChangeItem],
    summary="Inferred quarter-over-quarter 13F position changes (not verified trades)",
)
async def get_13f_changes(
    manager_cik: str = Query(...),
    current_period: date = Query(...),
    previous_period: date = Query(...),
    session: AsyncSession = Depends(get_db_session),
) -> list[Position13FChangeItem]:
    if previous_period >= current_period:
        raise IFIException(
            message="previous_period must be earlier than current_period.",
            status_code=422,
            error_code="invalid_period_range",
        )
    return await SecOwnershipAnalyticsService(session).compare_13f_positions(
        manager_cik=manager_cik,
        current_period=current_period,
        previous_period=previous_period,
    )


@router.get("/ownership/13d-g", summary="List Schedule 13D/13G beneficial ownership disclosures")
async def list_13dg(
    cusip: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    stmt = select(SecOwnershipDisclosure)
    if cusip:
        stmt = stmt.where(SecOwnershipDisclosure.cusip == cusip.strip().upper())
    total = int((await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = list(
        (
            await session.execute(
                stmt.order_by(desc(SecOwnershipDisclosure.filing_date))
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [SecOwnershipDisclosureResponse.model_validate(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/insider-transactions", summary="List Form 4 insider transactions")
async def list_insider_transactions(
    issuer_cik: str | None = Query(default=None),
    transaction_code: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    stmt = select(SecInsiderTransaction)
    if issuer_cik:
        stmt = stmt.where(SecInsiderTransaction.issuer_cik == _cik(issuer_cik))
    if transaction_code:
        stmt = stmt.where(SecInsiderTransaction.transaction_code == transaction_code.strip().upper())
    total = int((await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = list(
        (
            await session.execute(
                stmt.order_by(desc(SecInsiderTransaction.filing_date))
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [SecInsiderTransactionResponse.model_validate(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/sync-runs", summary="List SEC EDGAR ingestion runs")
async def list_sync_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    total = int((await session.execute(select(func.count()).select_from(SecFilingIngestionRun))).scalar_one())
    rows = list(
        (
            await session.execute(
                select(SecFilingIngestionRun)
                .order_by(desc(SecFilingIngestionRun.id))
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [SecSyncRunResponse.model_validate(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/sync/companies", response_model=SecSyncRunResponse, status_code=status.HTTP_201_CREATED)
async def sync_companies(
    payload: SecCompanySyncRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> SecSyncRunResponse:
    provider = _require_sec_ready(request)
    redis_client = getattr(request.app.state, "redis_client", None)
    policy_service = getattr(request.app.state, "data_access_policy_service", None)
    pub = SecEventPublisher(redis_client, policy_service=policy_service) if redis_client else None
    svc = SecIngestionService(
        session=session,
        provider=provider,
        settings=request.app.state.settings,
        event_publisher=pub,
        policy_service=policy_service,
    )
    run = await svc.sync_companies_from_tickers(limit=payload.limit)
    return SecSyncRunResponse.model_validate(run)


@router.post("/sync/filings", response_model=SecSyncRunResponse, status_code=status.HTTP_201_CREATED)
async def sync_filings(
    payload: SecFilingsSyncRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> SecSyncRunResponse:
    provider = _require_sec_ready(request)
    redis_client = getattr(request.app.state, "redis_client", None)
    policy_service = getattr(request.app.state, "data_access_policy_service", None)
    pub = SecEventPublisher(redis_client, policy_service=policy_service) if redis_client else None
    svc = SecIngestionService(
        session=session,
        provider=provider,
        settings=request.app.state.settings,
        event_publisher=pub,
        policy_service=policy_service,
    )
    try:
        run = await svc.sync_filings(
            ciks=payload.ciks,
            form_types=payload.form_types,
            include_historical_files=payload.include_historical_files,
            sync_xbrl=payload.sync_xbrl,
            xbrl_concepts=set(payload.xbrl_concepts) if payload.xbrl_concepts else None,
        )
    except SecValidationError as exc:
        raise IFIException(message=str(exc), status_code=422, error_code="invalid_sec_request") from exc
    return SecSyncRunResponse.model_validate(run)


@router.post("/sync/ownership", response_model=SecSyncRunResponse, status_code=status.HTTP_201_CREATED)
async def sync_ownership(
    payload: SecOwnershipSyncRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> SecSyncRunResponse:
    provider = _require_sec_ready(request)
    redis_client = getattr(request.app.state, "redis_client", None)
    policy_service = getattr(request.app.state, "data_access_policy_service", None)
    pub = SecEventPublisher(redis_client, policy_service=policy_service) if redis_client else None
    svc = SecIngestionService(
        session=session,
        provider=provider,
        settings=request.app.state.settings,
        event_publisher=pub,
        policy_service=policy_service,
    )
    try:
        run = await svc.sync_ownership_for_cik(
            cik=payload.cik,
            form_types=payload.form_types,
            max_filings=payload.max_filings,
        )
    except SecValidationError as exc:
        raise IFIException(message=str(exc), status_code=422, error_code="invalid_sec_request") from exc
    return SecSyncRunResponse.model_validate(run)

