"""API of stock intelligence. Every report belongs to the user who asked for it."""

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.intelligence.service import StockIntelligenceService
from app.security.dependencies import require_permission
from app.security.enums import PermissionCode
from app.security.schemas import AuthenticatedPrincipal

router = APIRouter(prefix="/intelligence", tags=["Stock Intelligence"])
_READ = require_permission(PermissionCode.FUNDAMENTALS_READ)


def _service(request: Request) -> StockIntelligenceService:
    return request.app.state.intelligence_service


@router.get("/stocks", summary="Watchlist stocks with their newest intelligence report")
async def list_stocks(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await _service(request).list_watchlist(owner_user_id=principal.user_id, session=session)
    return {"items": [i.model_dump(mode="json") for i in items], "total": len(items)}


@router.get("/stocks/{exchange}/{symbol}", summary="Newest intelligence report of a stock")
async def get_report(
    request: Request,
    exchange: str,
    symbol: str,
    principal: AuthenticatedPrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    report = await _service(request).get_latest(
        exchange=exchange, symbol=symbol, owner_user_id=principal.user_id, session=session
    )
    return {"report": report.model_dump(mode="json") if report else None}


@router.post("/stocks/{exchange}/{symbol}/evaluate", summary="Run the specialists and the Jury now")
async def evaluate_stock(
    request: Request,
    exchange: str,
    symbol: str,
    use_local_ai: bool = Query(default=False, description="Also ask the free local model for a short text."),
    principal: AuthenticatedPrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    report = await _service(request).evaluate(
        exchange=exchange, symbol=symbol, owner_user_id=principal.user_id, is_owner=principal.is_super_admin,
        use_local_ai=use_local_ai, session=session,
    )
    await session.commit()
    return {"report": report.model_dump(mode="json")}


@router.get("/stocks/{exchange}/{symbol}/history", summary="How the verdict changed over time")
async def get_history(
    request: Request,
    exchange: str,
    symbol: str,
    limit: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await _service(request).history(
        exchange=exchange, symbol=symbol, owner_user_id=principal.user_id, limit=limit, session=session
    )
    return {"items": [i.model_dump(mode="json") for i in items], "total": len(items)}
