"""Owner-only read-only API routes for Market Data Quality monitoring."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.market_data.quality.quality_engine import MarketDataQualityEngine

router = APIRouter(prefix="/market-data/quality", tags=["Market Data Quality"])

_ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _require_owner_quality_engine(request: Request) -> MarketDataQualityEngine:
    settings = request.app.state.settings
    if settings.UPSTOX_ACCESS_MODE != "personal":
        raise IFIException(
            message="Personal quality endpoints require personal access mode.",
            status_code=403,
            error_code="quality_owner_only",
        )
    client_host = request.client.host if request.client else ""
    if client_host not in _ALLOWED_LOCAL_HOSTS:
        raise IFIException(
            message="Personal market-data quality endpoints are restricted to local owner access.",
            status_code=403,
            error_code="quality_owner_only",
        )
    engine = getattr(request.app.state, "quality_engine", None)
    if engine is None:
        engine = MarketDataQualityEngine()
        request.app.state.quality_engine = engine
    return engine


@router.get("/overview", summary="Overall personal market-data quality metrics")
async def quality_overview(request: Request) -> dict[str, Any]:
    engine = _require_owner_quality_engine(request)
    ws = getattr(request.app.state, "upstox_ws_manager", None)
    overview = engine.get_overview().model_dump()
    overview["stale_instrument_count"] = sum(
        1 for st in engine.staleness_monitor.list_states() if st.is_stale
    )
    overview["last_heartbeat_at"] = (
        engine.staleness_monitor.last_heartbeat_at.isoformat()
        if engine.staleness_monitor.last_heartbeat_at
        else None
    )
    overview["provider_connection_state"] = (
        "CONNECTED" if (ws and ws.connected) else "DISCONNECTED"
    )
    return overview


@router.get("/providers", summary="Per-provider quality scores")
async def quality_providers(request: Request) -> dict[str, Any]:
    engine = _require_owner_quality_engine(request)
    overview = engine.get_overview()
    return {"providers": overview.per_provider_scores}


@router.get("/instruments", summary="Per-instrument quality scores")
async def quality_instruments(request: Request) -> dict[str, Any]:
    engine = _require_owner_quality_engine(request)
    overview = engine.get_overview()
    return {"instruments": overview.per_instrument_scores}


@router.get("/instruments/{instrument_key:path}", summary="Single instrument quality and staleness")
async def quality_instrument_detail(instrument_key: str, request: Request) -> dict[str, Any]:
    engine = _require_owner_quality_engine(request)
    overview = engine.get_overview()
    score = overview.per_instrument_scores.get(instrument_key)
    staleness = [
        st.model_dump()
        for st in engine.staleness_monitor.list_states()
        if st.provider_instrument_key == instrument_key
    ]
    return {
        "instrument_key": instrument_key,
        "quality_score": score,
        "staleness": staleness[0] if staleness else None,
    }


@router.get("/rejections", summary="Recent bounded market-data rejection diagnostics")
async def quality_rejections(
    request: Request,
    limit: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    engine = _require_owner_quality_engine(request)
    items = [r.model_dump() for r in engine.get_rejections(limit=limit)]
    return {"items": items, "total": len(items)}


@router.get("/staleness", summary="Per-instrument staleness and connection monitor")
async def quality_staleness(request: Request) -> dict[str, Any]:
    engine = _require_owner_quality_engine(request)
    states = [st.model_dump() for st in engine.staleness_monitor.list_states()]
    return {
        "ws_connected": engine.staleness_monitor.ws_connected,
        "feed_interruptions": engine.staleness_monitor.feed_interruptions,
        "last_heartbeat_at": (
            engine.staleness_monitor.last_heartbeat_at.isoformat()
            if engine.staleness_monitor.last_heartbeat_at
            else None
        ),
        "instruments": states,
    }


@router.get("/sessions", summary="Current Indian market segment session states (IST)")
async def quality_sessions(request: Request) -> dict[str, Any]:
    engine = _require_owner_quality_engine(request)
    now_utc = datetime.now(timezone.utc)
    segments = ("NSE_EQ", "NSE_INDEX", "NSE_FO", "BSE_EQ", "BSE_INDEX")
    sessions = {}
    for seg in segments:
        state, reason = engine.session_validator.get_session_state(
            segment=seg,
            timestamp_utc=now_utc,
        )
        sessions[seg] = {"state": state.value, "reason": reason}
    return {"timestamp_utc": now_utc.isoformat(), "segments": sessions}
