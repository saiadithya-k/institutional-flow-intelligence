"""API routes for M3.1 Fundamental Data Foundation & M3.2 Calculation Engine."""

from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.database.session import create_db_engine, create_session_factory
from app.fundamental.enums import AccountingScope, PeriodType
from app.fundamental.service import FundamentalDataService

router = APIRouter(prefix="/fundamentals", tags=["Fundamental Intelligence"])


def _get_service(request: Request) -> FundamentalDataService:
    svc = getattr(request.app.state, "fundamental_service", None)
    if svc is None:
        svc = FundamentalDataService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
            event_backbone=getattr(request.app.state, "event_backbone_service", None),
        )
        request.app.state.fundamental_service = svc
    return svc


def _with_session(request: Request, svc: FundamentalDataService) -> Any:
    factory = getattr(request.app.state, "db_session_factory", None)
    if factory is None:
        settings = getattr(request.app.state, "settings", None)
        if settings is not None:
            engine = create_db_engine(settings.DATABASE_URL)
            factory = create_session_factory(engine)
            request.app.state.db_session_factory = factory
    return factory


@router.get("/health", summary="Fundamental data foundation health")
async def get_fundamentals_health() -> dict[str, Any]:
    return {"status": "healthy", "module": "fundamental_data_foundation", "version": "3.2.0"}


@router.get("/companies", summary="List public fundamental companies")
async def list_fundamental_companies(request: Request) -> dict[str, Any]:
    svc = _get_service(request)
    if svc.session is not None:
        rows = await svc.list_companies()
    else:
        factory = _with_session(request, svc)
        if factory is None:
            return {"items": [], "total": 0}
        async with factory() as session:
            scoped = FundamentalDataService(policy_service=svc.policy_service, session=session)
            rows = await scoped.list_companies()
    items = [
        {
            "id": r.id,
            "instrument_id": r.instrument_id,
            "isin": r.isin,
            "nse_symbol": r.nse_symbol,
            "bse_scrip_code": r.bse_scrip_code,
            "company_name": r.company_name,
            "sector": r.sector,
            "currency": r.currency,
        }
        for r in rows
    ]
    return {"items": items, "total": len(items)}


@router.get("/companies/{instrument_id}", summary="Get fundamental company profile")
async def get_fundamental_company(request: Request, instrument_id: int) -> dict[str, Any]:
    svc = _get_service(request)
    row = None
    if svc.session is not None:
        row = await svc.get_company(instrument_id)
    else:
        factory = _with_session(request, svc)
        if factory is not None:
            async with factory() as session:
                scoped = FundamentalDataService(policy_service=svc.policy_service, session=session)
                row = await scoped.get_company(instrument_id)
    if row is None:
        raise IFIException(
            status_code=404,
            error_code="FUNDAMENTAL_COMPANY_NOT_FOUND",
            message=f"Fundamental company for instrument {instrument_id} not found.",
        )
    return {
        "id": row.id,
        "instrument_id": row.instrument_id,
        "isin": row.isin,
        "cin": row.cin,
        "nse_symbol": row.nse_symbol,
        "bse_scrip_code": row.bse_scrip_code,
        "company_name": row.company_name,
        "sector": row.sector,
        "industry": row.industry,
        "currency": row.currency,
        "fiscal_year_end_month": row.fiscal_year_end_month,
    }


@router.get("/companies/{instrument_id}/filings", summary="List company filings with provenance")
async def list_company_filings(request: Request, instrument_id: int) -> dict[str, Any]:
    svc = _get_service(request)
    rows = []
    if svc.session is not None:
        rows = await svc.list_filings(instrument_id)
    else:
        factory = _with_session(request, svc)
        if factory is not None:
            async with factory() as session:
                scoped = FundamentalDataService(policy_service=svc.policy_service, session=session)
                rows = await scoped.list_filings(instrument_id)
    items = [
        {
            "id": r.id,
            "filing_type": r.filing_type,
            "exchange_code": r.exchange_code,
            "document_identifier": r.document_identifier,
            "title": r.title,
            "publication_date": r.publication_date.isoformat(),
            "source_url": r.source_url,
            "source_name": r.source_name,
            "extraction_status": r.extraction_status,
            "verification_status": r.verification_status,
        }
        for r in rows
    ]
    return {"items": items, "total": len(items)}


@router.get("/companies/{instrument_id}/financials", summary="List company financial facts")
async def list_company_financials(
    request: Request,
    instrument_id: int,
    period_type: PeriodType | None = Query(default=None),
    accounting_scope: AccountingScope | None = Query(default=None),
) -> dict[str, Any]:
    svc = _get_service(request)
    rows = []
    if svc.session is not None:
        rows = await svc.list_financials(
            instrument_id, period_type=period_type, accounting_scope=accounting_scope
        )
    else:
        factory = _with_session(request, svc)
        if factory is not None:
            async with factory() as session:
                scoped = FundamentalDataService(policy_service=svc.policy_service, session=session)
                rows = await scoped.list_financials(
                    instrument_id, period_type=period_type, accounting_scope=accounting_scope
                )
    items = [
        {
            "id": r.id,
            "concept": r.concept,
            "label": r.label,
            "period_type": r.period_type,
            "financial_year": r.financial_year,
            "period_start": r.period_start.isoformat(),
            "period_end": r.period_end.isoformat(),
            "value": str(r.value),
            "currency": r.currency,
            "unit": r.unit,
            "accounting_scope": r.accounting_scope,
            "revision_status": r.revision_status,
            "revision_number": r.revision_number,
            "source_url": r.source_url,
            "source_name": r.source_name,
            "verification_status": r.verification_status,
        }
        for r in rows
    ]
    return {"items": items, "total": len(items)}


@router.get("/companies/{instrument_id}/shareholding", summary="List shareholding snapshots")
async def list_company_shareholding(request: Request, instrument_id: int) -> dict[str, Any]:
    svc = _get_service(request)
    rows = []
    if svc.session is not None:
        rows = await svc.list_shareholding(instrument_id)
    else:
        factory = _with_session(request, svc)
        if factory is not None:
            async with factory() as session:
                scoped = FundamentalDataService(policy_service=svc.policy_service, session=session)
                rows = await scoped.list_shareholding(instrument_id)
    items = [
        {
            "id": r.id,
            "as_of_date": r.as_of_date.isoformat(),
            "quarter_label": r.quarter_label,
            "promoter_pct": str(r.promoter_pct),
            "promoter_pledge_pct": str(r.promoter_pledge_pct) if r.promoter_pledge_pct is not None else None,
            "fii_pct": str(r.fii_pct) if r.fii_pct is not None else None,
            "dii_pct": str(r.dii_pct) if r.dii_pct is not None else None,
            "public_pct": str(r.public_pct) if r.public_pct is not None else None,
            "source_url": r.source_url,
            "source_name": r.source_name,
        }
        for r in rows
    ]
    return {"items": items, "total": len(items)}


@router.get("/companies/{instrument_id}/announcements", summary="List corporate announcements")
async def list_company_announcements(request: Request, instrument_id: int) -> dict[str, Any]:
    svc = _get_service(request)
    rows = []
    if svc.session is not None:
        rows = await svc.list_announcements(instrument_id)
    else:
        factory = _with_session(request, svc)
        if factory is not None:
            async with factory() as session:
                scoped = FundamentalDataService(policy_service=svc.policy_service, session=session)
                rows = await scoped.list_announcements(instrument_id)
    items = [
        {
            "id": r.id,
            "event_category": r.event_category,
            "headline": r.headline,
            "summary": r.summary,
            "publication_date": r.publication_date.isoformat(),
            "document_identifier": r.document_identifier,
            "source_url": r.source_url,
            "source_name": r.source_name,
            "is_material": r.is_material,
        }
        for r in rows
    ]
    return {"items": items, "total": len(items)}


async def _run_metrics(
    request: Request,
    instrument_id: int,
    accounting_scope: AccountingScope,
) -> Any:
    svc = _get_service(request)
    if svc.session is not None:
        res = await svc.calculate_company_metrics(
            instrument_id, accounting_scope=accounting_scope, publish_events=False
        )
    else:
        factory = _with_session(request, svc)
        if factory is None:
            res = None
        else:
            async with factory() as session:
                scoped = FundamentalDataService(policy_service=svc.policy_service, session=session)
                res = await scoped.calculate_company_metrics(
                    instrument_id, accounting_scope=accounting_scope, publish_events=False
                )
    if res is None:
        raise IFIException(
            status_code=404,
            error_code="FUNDAMENTAL_COMPANY_NOT_FOUND",
            message=f"Fundamental company for instrument {instrument_id} not found.",
        )
    return res


@router.get("/companies/{instrument_id}/metrics", summary="All deterministic metrics (annual, quarterly, TTM)")
async def get_company_metrics(
    request: Request,
    instrument_id: int,
    accounting_scope: AccountingScope = Query(default=AccountingScope.CONSOLIDATED),
) -> dict[str, Any]:
    res = await _run_metrics(request, instrument_id, accounting_scope)
    return res.model_dump(mode="json")


@router.get("/companies/{instrument_id}/metrics/quarterly", summary="Latest quarterly deterministic metrics")
async def get_company_quarterly_metrics(
    request: Request,
    instrument_id: int,
    accounting_scope: AccountingScope = Query(default=AccountingScope.CONSOLIDATED),
) -> dict[str, Any]:
    res = await _run_metrics(request, instrument_id, accounting_scope)
    return {
        "instrument_id": instrument_id,
        "accounting_scope": accounting_scope.value,
        "items": [m.model_dump(mode="json") for m in res.quarterly_metrics],
        "total": len(res.quarterly_metrics),
    }


@router.get("/companies/{instrument_id}/metrics/annual", summary="Latest annual deterministic metrics")
async def get_company_annual_metrics(
    request: Request,
    instrument_id: int,
    accounting_scope: AccountingScope = Query(default=AccountingScope.CONSOLIDATED),
) -> dict[str, Any]:
    res = await _run_metrics(request, instrument_id, accounting_scope)
    return {
        "instrument_id": instrument_id,
        "accounting_scope": accounting_scope.value,
        "items": [m.model_dump(mode="json") for m in res.annual_metrics],
        "total": len(res.annual_metrics),
    }


@router.get("/companies/{instrument_id}/metrics/ttm", summary="Trailing twelve months (TTM) metrics")
async def get_company_ttm_metrics(
    request: Request,
    instrument_id: int,
    accounting_scope: AccountingScope = Query(default=AccountingScope.CONSOLIDATED),
) -> dict[str, Any]:
    res = await _run_metrics(request, instrument_id, accounting_scope)
    return {
        "instrument_id": instrument_id,
        "accounting_scope": accounting_scope.value,
        "items": [m.model_dump(mode="json") for m in res.ttm_metrics],
        "total": len(res.ttm_metrics),
    }


@router.get("/companies/{instrument_id}/trends", summary="Historical annual and quarterly metric trends")
async def get_company_trends(
    request: Request,
    instrument_id: int,
    accounting_scope: AccountingScope = Query(default=AccountingScope.CONSOLIDATED),
) -> dict[str, Any]:
    res = await _run_metrics(request, instrument_id, accounting_scope)
    return {
        "instrument_id": instrument_id,
        "accounting_scope": accounting_scope.value,
        "items": [m.model_dump(mode="json") for m in res.trends],
        "total": len(res.trends),
    }


@router.get("/companies/{instrument_id}/anomalies", summary="Deterministic financial anomaly investigation flags")
async def get_company_anomalies(
    request: Request,
    instrument_id: int,
    accounting_scope: AccountingScope = Query(default=AccountingScope.CONSOLIDATED),
) -> dict[str, Any]:
    res = await _run_metrics(request, instrument_id, accounting_scope)
    return {
        "instrument_id": instrument_id,
        "accounting_scope": accounting_scope.value,
        "items": [a.model_dump(mode="json") for a in res.anomalies],
        "total": len(res.anomalies),
    }


@router.get("/companies/{instrument_id}/data-quality", summary="Financial input validation and completeness report")
async def get_company_data_quality(
    request: Request,
    instrument_id: int,
    accounting_scope: AccountingScope = Query(default=AccountingScope.CONSOLIDATED),
) -> dict[str, Any]:
    res = await _run_metrics(request, instrument_id, accounting_scope)
    return res.data_quality.model_dump(mode="json")


@router.get("/llm/health", summary="Zero-cost local AI gateway health check")
async def get_local_llm_health(request: Request) -> dict[str, Any]:
    from app.fundamental.llm import LocalAIGatewayService

    gw = getattr(request.app.state, "local_llm_gateway", None)
    if gw is None:
        gw = LocalAIGatewayService()
        request.app.state.local_llm_gateway = gw
    status = await gw.health_check()
    return status.model_dump(mode="json")


@router.get("/evidence/summary", summary="Public evidence ingestion and extraction summary")
async def get_evidence_summary(request: Request) -> dict[str, Any]:
    from app.entitlements.enums import DataAccessScope
    from app.fundamental.evidence import EvidenceIntelligenceService

    ev_svc = getattr(request.app.state, "evidence_service", None)
    if ev_svc is None:
        ev_svc = EvidenceIntelligenceService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
            event_backbone=getattr(request.app.state, "event_backbone_service", None),
        )
        request.app.state.evidence_service = ev_svc
    return ev_svc.summary(scope=DataAccessScope.TEAM)
