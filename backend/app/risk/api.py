"""FastAPI routes for M3.6 Deterministic Risk Management Engine (JWT + RBAC + Ownership enforced)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import IFIException
from app.database.session import get_db_session
from app.paper_trading.service import PaperTradingService
from app.risk.schemas import (
    RiskEvaluationRequest,
    RiskLimitsConfig,
)
from app.risk.service import RiskManagementService
from app.security.dependencies import require_permission
from app.security.enums import PermissionCode
from app.security.schemas import AuthenticatedPrincipal

router = APIRouter(prefix="/risk", tags=["Risk Management"])


def _get_risk_service(request: Request) -> RiskManagementService:
    svc = getattr(request.app.state, "risk_service", None)
    if svc is None:
        svc = RiskManagementService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
            event_backbone=getattr(request.app.state, "event_backbone_service", None),
            monitoring_service=getattr(request.app.state, "monitoring_service", None),
        )
        request.app.state.risk_service = svc
    return svc


def _get_paper_service(request: Request) -> PaperTradingService:
    svc = getattr(request.app.state, "paper_trading_service", None)
    if svc is None:
        svc = PaperTradingService(
            settings=request.app.state.settings,
            risk_service=_get_risk_service(request),
            event_backbone=getattr(request.app.state, "event_backbone_service", None),
            monitoring_service=getattr(request.app.state, "monitoring_service", None),
        )
        request.app.state.paper_trading_service = svc
    return svc


def _verified_owner(
    paper_svc: PaperTradingService,
    principal: AuthenticatedPrincipal,
    x_ifi_owner: str | None,
) -> str:
    return paper_svc.validate_owner_consistency(
        principal_user_id=principal.user_id,
        principal_username=principal.username,
        x_ifi_owner=x_ifi_owner,
    )


@router.get("/health", summary="Risk engine health and safety status")
async def risk_health(
    request: Request,
    _: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.RISK_READ)),
) -> dict[str, Any]:
    _get_risk_service(request)
    settings = getattr(request.app.state, "settings", None)
    live_enabled = bool(getattr(settings, "ENABLE_LIVE_TRADING", False))
    if live_enabled:
        raise IFIException(
            status_code=403,
            error_code="LIVE_TRADING_DISABLED",
            message="Safety violation: ENABLE_LIVE_TRADING must remain false.",
        )
    return {
        "status": "healthy",
        "paper_trading_only": True,
        "live_trading_enabled": False,
        "config_version": "3.6.0",
    }


@router.get("/portfolio/{account_id}", summary="Compute portfolio risk metrics for an owned paper account")
async def get_portfolio_risk(
    account_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.RISK_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    paper_svc = _get_paper_service(request)
    risk_svc = _get_risk_service(request)
    owner = _verified_owner(paper_svc, principal, x_ifi_owner)
    acct = await paper_svc._get_owned_account(account_id=account_id, owner_id=owner, session=session)
    ctx = await paper_svc.build_portfolio_context(account=acct, session=session)
    metrics = risk_svc.compute_portfolio_metrics(ctx)
    return metrics.model_dump(mode="json")


@router.get("/exposure/{account_id}", summary="Get sector and instrument exposure breakdown for an owned account")
async def get_portfolio_exposure(
    account_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.RISK_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    paper_svc = _get_paper_service(request)
    risk_svc = _get_risk_service(request)
    owner = _verified_owner(paper_svc, principal, x_ifi_owner)
    acct = await paper_svc._get_owned_account(account_id=account_id, owner_id=owner, session=session)
    ctx = await paper_svc.build_portfolio_context(account=acct, session=session)
    metrics = risk_svc.compute_portfolio_metrics(ctx)
    return {
        "account_id": str(account_id),
        "gross_exposure": str(metrics.gross_exposure),
        "net_exposure": str(metrics.net_exposure),
        "gross_exposure_pct": str(metrics.gross_exposure_pct),
        "sector_concentrations": {k: str(v) for k, v in metrics.sector_concentrations.items()},
        "instrument_concentrations": {k: str(v) for k, v in metrics.instrument_concentrations.items()},
        "diversification_hhi": str(metrics.diversification_hhi),
    }


@router.get("/limits/{account_id}", summary="Get configured risk limits for an owned account")
async def get_risk_limits(
    account_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.RISK_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    paper_svc = _get_paper_service(request)
    risk_svc = _get_risk_service(request)
    owner = _verified_owner(paper_svc, principal, x_ifi_owner)
    await paper_svc._get_owned_account(account_id=account_id, owner_id=owner, session=session)
    limits = await risk_svc.get_limits(account_id, session=session)
    return limits.model_dump(mode="json")


@router.put("/limits/{account_id}", summary="Update configurable risk limits for an owned account")
async def update_risk_limits(
    account_id: UUID,
    limits: RiskLimitsConfig,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.RISK_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    paper_svc = _get_paper_service(request)
    risk_svc = _get_risk_service(request)
    owner = _verified_owner(paper_svc, principal, x_ifi_owner)
    await paper_svc._get_owned_account(account_id=account_id, owner_id=owner, session=session)
    saved = await risk_svc.set_limits(account_id, limits, session=session)
    await session.commit()
    return saved.model_dump(mode="json")


@router.post("/evaluate", summary="Deterministically evaluate an order against risk constraints")
async def evaluate_risk(
    body: RiskEvaluationRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.RISK_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    paper_svc = _get_paper_service(request)
    risk_svc = _get_risk_service(request)
    owner = _verified_owner(paper_svc, principal, x_ifi_owner)
    if body.portfolio is None:
        acct = await paper_svc._get_owned_account(
            account_id=body.order.account_id,
            owner_id=owner,
            session=session,
        )
        body.portfolio = await paper_svc.build_portfolio_context(account=acct, session=session)
    decision = await risk_svc.evaluate(body, session=session)
    await session.commit()
    return decision.model_dump(mode="json")
