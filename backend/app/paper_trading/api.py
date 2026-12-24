"""FastAPI routes for M3.6 Paper Execution & Portfolio Accounting (JWT + RBAC + Ownership enforced)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import IFIException
from app.database.session import get_db_session
from app.paper_trading.schemas import CreatePaperAccountRequest, PlacePaperOrderRequest
from app.paper_trading.service import PaperTradingService
from app.risk.api import _get_paper_service
from app.security.dependencies import require_permission
from app.security.enums import PermissionCode
from app.security.schemas import AuthenticatedPrincipal

router = APIRouter(tags=["Paper Execution & Portfolio"])


def _verified_owner(
    svc: PaperTradingService,
    principal: AuthenticatedPrincipal,
    x_ifi_owner: str | None,
) -> str:
    return svc.validate_owner_consistency(
        principal_user_id=principal.user_id,
        principal_username=principal.username,
        x_ifi_owner=x_ifi_owner,
    )


@router.get("/paper/accounts", summary="List paper accounts owned by the authenticated user")
async def list_paper_accounts(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    items = await svc.list_accounts(owner_id=owner, session=session)
    return {"items": [a.model_dump(mode="json") for a in items], "total": len(items)}


@router.post("/paper/accounts", summary="Create an isolated paper-trading account")
async def create_paper_account(
    body: CreatePaperAccountRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_CREATE)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    acct = await svc.create_account(owner_id=owner, req=body, session=session)
    await session.commit()
    return acct.model_dump(mode="json")


@router.get("/paper/accounts/{account_id}", summary="Get owned paper account details")
async def get_paper_account(
    account_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    acct = await svc.get_account(account_id=account_id, owner_id=owner, session=session)
    return acct.model_dump(mode="json")


@router.post("/paper/orders", summary="Evaluate and simulate a paper order")
async def place_paper_order(
    body: PlacePaperOrderRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_CREATE)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    order = await svc.place_order(owner_id=owner, req=body, session=session)
    await session.commit()
    return order.model_dump(mode="json")


@router.get("/paper/orders/{order_id}", summary="Get paper order status")
async def get_paper_order(
    order_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    order = await svc.get_order(order_id=order_id, owner_id=owner, session=session)
    return order.model_dump(mode="json")


@router.post("/paper/orders/{order_id}/cancel", summary="Cancel a non-terminal paper order")
async def cancel_paper_order(
    order_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_CREATE)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    order = await svc.cancel_order(order_id=order_id, owner_id=owner, session=session)
    await session.commit()
    return order.model_dump(mode="json")


@router.get("/paper/accounts/{account_id}/positions", summary="List paper positions for an owned account")
async def list_paper_positions(
    account_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    items = await svc.list_positions(account_id=account_id, owner_id=owner, session=session)
    return {"items": [p.model_dump(mode="json") for p in items], "total": len(items)}


@router.get("/paper/accounts/{account_id}/orders", summary="List the newest paper orders for an owned account")
async def list_paper_orders(
    account_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    items = await svc.list_orders(account_id=account_id, owner_id=owner, session=session)
    return {"items": [o.model_dump(mode="json") for o in items], "total": len(items)}


@router.get("/paper/accounts/{account_id}/trades", summary="List simulated paper trades for an owned account")
async def list_paper_trades(
    account_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    items = await svc.list_trades(account_id=account_id, owner_id=owner, session=session)
    return {"items": [t.model_dump(mode="json") for t in items], "total": len(items)}


@router.get("/paper/accounts/{account_id}/ledger", summary="List auditable paper cash & position ledger entries")
async def list_paper_ledger(
    account_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    items = await svc.list_ledger(account_id=account_id, owner_id=owner, session=session)
    return {"items": [e.model_dump(mode="json") for e in items], "total": len(items)}


@router.get("/paper/accounts/{account_id}/performance", summary="Get paper portfolio performance and integrity status")
async def get_paper_performance(
    account_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    perf = await svc.get_performance(account_id=account_id, owner_id=owner, session=session)
    return perf.model_dump(mode="json")


@router.get("/paper/accounts/{account_id}/reconstruct", summary="Reconstruct cash & positions from the immutable ledger")
async def reconstruct_paper_portfolio(
    account_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.PAPER_READ)),
    x_ifi_owner: str | None = Header(default=None, alias="X-IFI-Owner"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_paper_service(request)
    owner = _verified_owner(svc, principal, x_ifi_owner)
    recon = await svc.reconstruct_portfolio_from_ledger(
        account_id=account_id, owner_id=owner, session=session
    )
    return recon.model_dump(mode="json")


@router.post("/trading/orders", summary="Fail-closed guard blocking all live trading requests")
@router.post("/paper/live-orders", summary="Fail-closed guard blocking live order conversion")
async def block_live_trading() -> dict[str, Any]:
    raise IFIException(
        status_code=403,
        error_code="LIVE_TRADING_DISABLED",
        message="Live real-money trading and brokerage order placement are permanently disabled.",
    )
