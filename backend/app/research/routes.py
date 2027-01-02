"""API of the research tools. Results are private to the user who ran them."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import IFIException
from app.database.session import get_db_session
from app.research.data import MAX_BARS, ResearchData, list_coverage, load_research_data
from app.research.models import ResearchRun
from app.research.prediction import evaluate_learning_agent, evaluate_prediction
from app.research.validation import compare_strategies
from app.security.dependencies import require_permission
from app.security.enums import PermissionCode
from app.security.schemas import AuthenticatedPrincipal

router = APIRouter(prefix="/research", tags=["Research and Validation"])
_READ = require_permission(PermissionCode.BACKTESTING_READ)
_CREATE = require_permission(PermissionCode.BACKTESTING_CREATE)
# These calculations use one processor core for several seconds, so only one runs at a time.
_ONE_AT_A_TIME = asyncio.Semaphore(1)


class ResearchKind(StrEnum):
    STRATEGIES = "STRATEGIES"
    PREDICTION = "PREDICTION"
    LEARNING_AGENT = "LEARNING_AGENT"


class ResearchRequest(BaseModel):
    kind: ResearchKind
    exchange: str = Field(min_length=1, max_length=32)
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: str = "1h"
    bars: int = Field(default=1500, ge=120, le=MAX_BARS)
    fee_bps: float = Field(default=10.0, ge=0, le=500)
    slippage_bps: float = Field(default=5.0, ge=0, le=500)
    horizon: int = Field(default=3, ge=1, le=24)


def _calculate(req: ResearchRequest, data: ResearchData) -> dict[str, Any]:
    costs = {"fee_bps": req.fee_bps, "slippage_bps": req.slippage_bps}
    run: dict[ResearchKind, Callable[[], dict[str, Any]]] = {
        ResearchKind.STRATEGIES: lambda: compare_strategies(data, **costs),
        ResearchKind.PREDICTION: lambda: evaluate_prediction(data, horizon=req.horizon, **costs),
        ResearchKind.LEARNING_AGENT: lambda: evaluate_learning_agent(data, **costs),
    }
    return run[req.kind]()


def _out(r: ResearchRun) -> dict[str, Any]:
    return {
        "run_id": str(r.id), "kind": r.kind, "exchange": r.exchange, "symbol": r.symbol, "timeframe": r.timeframe,
        "created_at": r.created_at.isoformat(), **r.result,
    }


@router.post("/runs", summary="Test strategies, prediction or the learning agent on stored history")
async def create_run(
    request: Request,
    req: ResearchRequest,
    principal: AuthenticatedPrincipal = Depends(_CREATE),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await load_research_data(
        exchange=req.exchange, symbol=req.symbol, timeframe=req.timeframe, bars=req.bars,
        is_owner=principal.is_super_admin, policy=request.app.state.data_access_policy_service, session=session,
    )
    async with _ONE_AT_A_TIME:
        result = await asyncio.to_thread(_calculate, req, data)
    run = ResearchRun(
        id=uuid4(), owner_user_id=principal.user_id, kind=req.kind.value, exchange=data.exchange, symbol=data.symbol,
        timeframe=data.timeframe, created_at=datetime.now(timezone.utc),
        result={
            "data": {
                "provider": data.provider_code, "bars": len(data.candles),
                "from": data.candles[0].open_time.isoformat(), "to": data.candles[-1].close_time.isoformat(),
                "missing_bars_pct": data.missing_bars_pct, "is_synthetic": data.is_synthetic,
                "buying_share": "reported" if data.taker_buy_share[-1] is not None else "estimated",
            },
            "result": result,
        },
    )
    session.add(run)
    await session.commit()
    return _out(run)


@router.get("/runs", summary="Your earlier research runs, newest first")
async def list_runs(
    kind: ResearchKind | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    query = select(ResearchRun).where(ResearchRun.owner_user_id == principal.user_id)
    if kind is not None:
        query = query.where(ResearchRun.kind == kind.value)
    rows = await session.scalars(query.order_by(ResearchRun.created_at.desc()).limit(limit))
    items = [_out(r) for r in rows]
    return {"items": items, "total": len(items)}


@router.get("/runs/{run_id}", summary="One research run")
async def get_run(
    run_id: UUID,
    principal: AuthenticatedPrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    row = await session.get(ResearchRun, run_id)
    if row is None or row.owner_user_id != principal.user_id:
        raise IFIException(status_code=404, error_code="RESEARCH_RUN_NOT_FOUND", message="Research run not found.")
    return _out(row)


@router.get("/coverage", summary="Stocks and timeframes with enough stored history to test")
async def get_coverage(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(_READ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await list_coverage(
        is_owner=principal.is_super_admin, policy=request.app.state.data_access_policy_service, session=session
    )
    return {"items": items, "total": len(items)}
