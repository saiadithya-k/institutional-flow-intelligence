"""Read-only API routes for M2.3.1 Trade Flow Classification."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request

from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import enforce_shared_pipeline_access
from app.market_data.flow.analytics_service import OrderFlowAnalyticsService
from app.market_data.flow.enums import AggregateStatus, CvdResetPolicy
from app.market_data.flow.normalization import list_provider_trade_capabilities
from app.market_data.flow.service import TradeFlowClassificationService

router = APIRouter(prefix="/market-flow", tags=["Market Flow Classification"])


def _get_flow_service(request: Request) -> TradeFlowClassificationService:
    svc = getattr(request.app.state, "trade_flow_service", None)
    if svc is None:
        svc = TradeFlowClassificationService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
            quality_engine=getattr(request.app.state, "quality_engine", None),
        )
        request.app.state.trade_flow_service = svc
    return svc


def _enforce_flow_read(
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


@router.get("/trades", summary="List classified trades with pagination and time filters")
async def list_classified_trades(
    request: Request,
    provider_code: str | None = Query(default=None),
    instrument_key: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    _enforce_flow_read(request, provider_code, scope)
    svc = _get_flow_service(request)
    items, total = svc.list_recent(
        instrument_key=instrument_key,
        provider_code=provider_code,
        start_time=start_time,
        end_time=end_time,
        page=page,
        page_size=page_size,
    )
    if scope != DataAccessScope.PERSONAL:
        items = [r for r in items if r.data_classification.value != "PERSONAL_RESTRICTED"]
        total = len(items)
    return {
        "items": [r.model_dump(mode="json") for r in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/classification/summary", summary="Aggregated trade-flow classification summary")
async def classification_summary(
    request: Request,
    provider_code: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    _enforce_flow_read(request, provider_code, scope)
    svc = _get_flow_service(request)
    items, _ = svc.list_recent(
        provider_code=provider_code,
        start_time=start_time,
        end_time=end_time,
        page=1,
        page_size=1000,
    )
    if scope != DataAccessScope.PERSONAL:
        items = [r for r in items if r.data_classification.value != "PERSONAL_RESTRICTED"]
    return svc.summarize(items).model_dump(mode="json")


@router.get(
    "/instruments/{instrument_key:path}/summary",
    summary="Per-instrument trade-flow classification summary",
)
async def instrument_flow_summary(
    instrument_key: str,
    request: Request,
    provider_code: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    _enforce_flow_read(request, provider_code, scope)
    svc = _get_flow_service(request)
    items, _ = svc.list_recent(
        instrument_key=instrument_key,
        provider_code=provider_code,
        start_time=start_time,
        end_time=end_time,
        page=1,
        page_size=1000,
    )
    if scope != DataAccessScope.PERSONAL:
        items = [r for r in items if r.data_classification.value != "PERSONAL_RESTRICTED"]
    return {
        "instrument_key": instrument_key,
        **svc.summarize(items).model_dump(mode="json"),
    }


@router.get("/providers/capabilities", summary="Provider trade-level execution capabilities")
async def provider_trade_capabilities() -> dict[str, Any]:
    caps = [c.model_dump() for c in list_provider_trade_capabilities()]
    return {"providers": caps}


@router.get("/health", summary="Trade Flow Classification Engine health and counters")
async def trade_flow_health(request: Request) -> dict[str, Any]:
    svc = _get_flow_service(request)
    return {
        "status": "healthy",
        "metrics": svc.observability_metrics().model_dump(),
        "capabilities_count": len(list_provider_trade_capabilities()),
    }


def _get_analytics_service(request: Request) -> OrderFlowAnalyticsService:
    svc = getattr(request.app.state, "order_flow_analytics_service", None)
    if svc is None:
        svc = OrderFlowAnalyticsService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
        )
        request.app.state.order_flow_analytics_service = svc
    return svc


@router.get("/aggregates", summary="List time-windowed volume and order-flow aggregates")
async def list_flow_aggregates(
    request: Request,
    provider_code: str | None = Query(default=None),
    instrument_key: str | None = Query(default=None),
    market: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    status: AggregateStatus | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    _enforce_flow_read(request, provider_code, scope)
    svc = _get_analytics_service(request)
    items = svc.aggregator.list_aggregates(
        instrument_key=instrument_key,
        provider_code=provider_code,
        market=market,
        timeframe=timeframe,
        status=status,
        start_time=start_time,
        end_time=end_time,
    )
    if scope != DataAccessScope.PERSONAL:
        items = [a for a in items if a.data_classification.value != "PERSONAL_RESTRICTED"]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [a.model_dump(mode="json") for a in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/instruments/{instrument_key:path}/aggregates", summary="Instrument order-flow aggregates")
async def instrument_aggregates(
    instrument_key: str,
    request: Request,
    provider_code: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    _enforce_flow_read(request, provider_code, scope)
    svc = _get_analytics_service(request)
    items = svc.aggregator.list_aggregates(
        instrument_key=instrument_key,
        provider_code=provider_code,
        timeframe=timeframe,
    )
    if scope != DataAccessScope.PERSONAL:
        items = [a for a in items if a.data_classification.value != "PERSONAL_RESTRICTED"]
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "instrument_key": instrument_key,
        "items": [a.model_dump(mode="json") for a in items[offset : offset + page_size]],
        "total": total,
    }


@router.get("/instruments/{instrument_key:path}/delta", summary="Instrument volume and trade-value delta")
async def instrument_delta(
    instrument_key: str,
    request: Request,
    provider_code: str | None = Query(default=None),
    timeframe: str = Query(default="1m"),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    _enforce_flow_read(request, provider_code, scope)
    svc = _get_analytics_service(request)
    items = svc.aggregator.list_aggregates(
        instrument_key=instrument_key,
        provider_code=provider_code,
        timeframe=timeframe,
    )
    if scope != DataAccessScope.PERSONAL:
        items = [a for a in items if a.data_classification.value != "PERSONAL_RESTRICTED"]
    return {
        "instrument_key": instrument_key,
        "timeframe": timeframe,
        "windows": [
            {
                "window_start": a.window_start.isoformat(),
                "volume_delta": str(a.volume_delta),
                "trade_value_delta": str(a.trade_value_delta),
                "buy_quantity": str(a.buy_quantity),
                "sell_quantity": str(a.sell_quantity),
                "unknown_quantity": str(a.unknown_quantity),
            }
            for a in items
        ],
    }


@router.get("/instruments/{instrument_key:path}/cvd", summary="Instrument Cumulative Volume Delta (CVD)")
async def instrument_cvd(
    instrument_key: str,
    request: Request,
    provider_code: str = Query(...),
    timeframe: str = Query(default="1m"),
    reset_policy: CvdResetPolicy = Query(default=CvdResetPolicy.SESSION),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    _enforce_flow_read(request, provider_code, scope)
    svc = _get_analytics_service(request)
    st = svc.aggregator.cvd_tracker.get_state(
        provider_code=provider_code.strip().upper(),
        instrument_key=instrument_key,
        timeframe=timeframe,
        reset_policy=reset_policy,
    )
    return {
        "instrument_key": instrument_key,
        "state": st.model_dump(mode="json") if st else None,
    }


@router.get("/instruments/{instrument_key:path}/imbalance", summary="Instrument directional volume imbalance")
async def instrument_imbalance(
    instrument_key: str,
    request: Request,
    provider_code: str | None = Query(default=None),
    timeframe: str = Query(default="1m"),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    _enforce_flow_read(request, provider_code, scope)
    svc = _get_analytics_service(request)
    items = svc.aggregator.list_aggregates(
        instrument_key=instrument_key,
        provider_code=provider_code,
        timeframe=timeframe,
    )
    if scope != DataAccessScope.PERSONAL:
        items = [a for a in items if a.data_classification.value != "PERSONAL_RESTRICTED"]
    return {
        "instrument_key": instrument_key,
        "timeframe": timeframe,
        "windows": [
            {
                "window_start": a.window_start.isoformat(),
                "volume_imbalance": str(a.volume_imbalance) if a.volume_imbalance is not None else None,
                "trade_value_imbalance": str(a.trade_value_imbalance) if a.trade_value_imbalance is not None else None,
                "unknown_ratio": str(a.unknown_ratio) if a.unknown_ratio is not None else None,
            }
            for a in items
        ],
    }


@router.get("/instruments/{instrument_key:path}/volume-surge", summary="Instrument descriptive volume surge")
async def instrument_volume_surge(
    instrument_key: str,
    request: Request,
    provider_code: str | None = Query(default=None),
    timeframe: str = Query(default="1m"),
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> dict[str, Any]:
    _enforce_flow_read(request, provider_code, scope)
    svc = _get_analytics_service(request)
    surge = svc.compute_volume_surge(
        instrument_key=instrument_key,
        timeframe=timeframe,
        provider_code=provider_code,
    )
    return {
        "instrument_key": instrument_key,
        "surge": surge.model_dump(mode="json") if surge else None,
    }


@router.get("/aggregation/health", summary="Order-flow and sector/market aggregation engine health and metrics")
async def aggregation_health(request: Request) -> dict[str, Any]:
    svc = _get_analytics_service(request)
    from app.market_data.aggregation.service import SectorMarketAggregationService

    agg_svc = getattr(request.app.state, "aggregation_service", None)
    if agg_svc is None:
        agg_svc = SectorMarketAggregationService(
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
        )
        request.app.state.aggregation_service = agg_svc
    return {
        "status": "healthy",
        "calculation_version": agg_svc.engine.config.calculation_version,
        "supported_timeframes": ["1m", "5m", "15m", "1h", "4h", "1d"],
        "metrics": svc.metrics().model_dump(),
        "sector_market_metrics": agg_svc.metrics().model_dump(mode="json"),
        "published_events": svc.published_events,
    }
