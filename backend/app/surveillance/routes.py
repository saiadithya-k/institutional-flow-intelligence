"""FastAPI routes and WebSocket endpoint for Institutional Activity Surveillance & In-App Alerts."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import IFIException
from app.database.session import get_db_session
from app.entitlements.enums import DataAccessScope
from app.security.dependencies import _LOCAL_OWNER_UUID, require_permission
from app.security.enums import PermissionCode, RoleName
from app.security.schemas import AuthenticatedPrincipal
from app.surveillance.enums import (
    AlertLifecycleState,
    AlertSeverity,
    FeedEventKind,
    PolicyCategory,
    SurveillanceDirection,
)
from app.surveillance.schemas import (
    AlertActionRequest,
    AlertPolicyUpdateRequest,
    SurveillancePreferenceUpdateRequest,
    WatchlistCreateRequest,
    WatchlistItemCreateRequest,
)
from app.surveillance.service import InstitutionalSurveillanceService

surveillance_router = APIRouter(prefix="/surveillance", tags=["Institutional Surveillance"])
alerts_router = APIRouter(prefix="/alerts", tags=["Surveillance In-App Alerts"])
surveillance_ws_router = APIRouter(tags=["Institutional Surveillance WebSocket"])


def _get_service(request: Request) -> InstitutionalSurveillanceService:
    svc = getattr(request.app.state, "surveillance_service", None)
    if svc is None:
        svc = InstitutionalSurveillanceService(
            settings=getattr(request.app.state, "settings", None),
            policy_service=getattr(request.app.state, "data_access_policy_service", None),
            institutional_service=getattr(request.app.state, "institutional_activity_service", None),
            flow_strength_service=getattr(request.app.state, "flow_strength_service", None),
            confirmation_service=getattr(request.app.state, "confirmation_service", None),
            event_backbone=getattr(request.app.state, "event_backbone_service", None),
        )
        request.app.state.surveillance_service = svc
    return svc


def _is_admin(principal: AuthenticatedPrincipal) -> bool:
    return bool(
        principal.is_super_admin
        or RoleName.ADMIN.value in principal.roles
        or RoleName.SUPER_ADMIN.value in principal.roles
    )


# ------------------------------------------------------------------
# /api/v1/surveillance/*
# ------------------------------------------------------------------
@surveillance_router.get("/status", summary="Institutional surveillance engine health and counters")
async def get_surveillance_status(
    request: Request,
    mine: bool = Query(default=False, description="Only your own and team data, also for an administrator"),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    status = await svc.get_status(
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin and not mine,
        session=session,
    )
    await session.commit()
    return status.model_dump(mode="json")


@surveillance_router.post("/cycle", summary="Run an idempotent surveillance evaluation cycle")
async def trigger_surveillance_cycle(
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    res = await svc.run_cycle(
        owner_user_id=principal.user_id,
        requested_scope=scope,
        session=session,
        publish_events=True,
    )
    await session.commit()
    return {
        "alerts_changed": [a.model_dump(mode="json") for a in res["alerts_changed"]],
        "feed_events": [f.model_dump(mode="json") for f in res["feed_events"]],
    }


@surveillance_router.get("/universe", summary="List monitored market universe surveillance states")
async def list_surveillance_universe(
    request: Request,
    market: str | None = Query(default=None),
    exchange: str | None = Query(default=None),
    direction: SurveillanceDirection | None = Query(default=None),
    watchlist_only: bool = Query(default=False),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    out = await svc.list_universe(
        owner_user_id=principal.user_id,
        market=market,
        exchange=exchange,
        direction=direction,
        watchlist_only=watchlist_only,
        search=search,
        page=page,
        page_size=page_size,
        session=session,
    )
    await session.commit()
    return out


@surveillance_router.get("/feed", summary="Chronological live institutional surveillance feed")
async def get_surveillance_feed(
    request: Request,
    kind: FeedEventKind | None = Query(default=None),
    watchlist_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = await svc.get_feed(
        owner_user_id=principal.user_id,
        kind=kind,
        watchlist_only=watchlist_only,
        limit=limit,
        session=session,
    )
    return {"items": [i.model_dump(mode="json") for i in items], "total": len(items)}


@surveillance_router.get("/stocks/{instrument_key:path}", summary="Stock surveillance investigation details")
async def investigate_stock(
    instrument_key: str,
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    res = await svc.get_stock_investigation(
        instrument_key=instrument_key,
        owner_user_id=principal.user_id,
        requested_scope=scope,
        session=session,
    )
    await session.commit()
    return res.model_dump(mode="json")


@surveillance_router.get("/incidents", summary="Alerts grouped into one incident per stock and direction")
async def list_surveillance_incidents(
    request: Request,
    include_closed: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await _get_service(request).list_incidents(
        owner_user_id=principal.user_id, open_only=not include_closed, limit=limit, session=session
    )
    return {"items": [i.model_dump(mode="json") for i in items], "total": len(items)}


@surveillance_router.get("/watchlists", summary="List user and authorized shared watchlists")
async def list_watchlists(
    request: Request,
    mine: bool = Query(default=False, description="Only your own and team data, also for an administrator"),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = await svc.list_watchlists(
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin and not mine,
        session=session,
    )
    await session.commit()
    return {"items": [w.model_dump(mode="json") for w in items], "total": len(items)}


@surveillance_router.post("/watchlists", summary="Create a personal or shared surveillance watchlist")
async def create_watchlist(
    body: WatchlistCreateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    wl = await svc.create_watchlist(
        owner_user_id=principal.user_id,
        req=body,
        is_admin=_is_admin(principal),
        session=session,
    )
    await session.commit()
    return wl.model_dump(mode="json")


@surveillance_router.post("/watchlists/{watchlist_id}/items", summary="Add instrument to priority watchlist")
async def add_watchlist_item(
    watchlist_id: UUID,
    body: WatchlistItemCreateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    item = await svc.add_watchlist_item(
        watchlist_id=watchlist_id,
        owner_user_id=principal.user_id,
        req=body,
        is_admin=_is_admin(principal),
        session=session,
    )
    await session.commit()
    return item.model_dump(mode="json")


@surveillance_router.delete("/watchlists/{watchlist_id}/items/{item_id}", summary="Remove instrument from priority watchlist")
async def remove_watchlist_item(
    watchlist_id: UUID,
    item_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    removed = await svc.remove_watchlist_item(
        watchlist_id=watchlist_id,
        item_id=item_id,
        owner_user_id=principal.user_id,
        is_admin=_is_admin(principal),
        session=session,
    )
    await session.commit()
    return {"removed": True, "item": removed.model_dump(mode="json")}


@surveillance_router.get("/preferences", summary="Get caller alert and surveillance preferences")
async def get_preferences(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    pref = await svc.get_preferences(owner_user_id=principal.user_id, session=session)
    await session.commit()
    return pref.model_dump(mode="json")


@surveillance_router.put("/preferences", summary="Update caller alert and surveillance preferences")
async def update_preferences(
    body: SurveillancePreferenceUpdateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    pref = await svc.update_preferences(owner_user_id=principal.user_id, req=body, session=session)
    await session.commit()
    return pref.model_dump(mode="json")


# ------------------------------------------------------------------
# /api/v1/alerts/*
# ------------------------------------------------------------------
@alerts_router.get("", summary="List user-isolated surveillance alerts")
async def list_alerts(
    request: Request,
    state: AlertLifecycleState | None = Query(default=None),
    direction: SurveillanceDirection | None = Query(default=None),
    unread_only: bool = Query(default=False),
    watchlist_only: bool = Query(default=False),
    category: PolicyCategory | None = Query(default=None),
    severity: AlertSeverity | None = Query(default=None),
    symbol: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    mine: bool = Query(default=False, description="Only your own and team data, also for an administrator"),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = await svc.list_alerts(
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin and not mine,
        state=state,
        direction=direction,
        unread_only=unread_only,
        watchlist_only=watchlist_only,
        category=category,
        severity=severity,
        symbol=symbol,
        session=session,
    )
    total = len(items)
    offset = (page - 1) * page_size
    return {
        "items": [a.model_dump(mode="json") for a in items[offset : offset + page_size]],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@alerts_router.get("/active", summary="List open/active surveillance alerts")
async def list_active_alerts(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    items = await svc.list_alerts(
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin,
        session=session,
    )
    active = [
        a
        for a in items
        if a.lifecycle_state
        in (
            AlertLifecycleState.DETECTED,
            AlertLifecycleState.VALIDATING,
            AlertLifecycleState.CONFIRMED,
            AlertLifecycleState.ACTIVE,
        )
    ]
    return {"items": [a.model_dump(mode="json") for a in active], "total": len(active)}


@alerts_router.get("/stats", summary="Get user-scoped alert counters")
async def get_alert_stats(
    request: Request,
    mine: bool = Query(default=False, description="Only your own and team data, also for an administrator"),
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    stats = await svc.get_alert_stats(
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin and not mine,
        session=session,
    )
    return stats.model_dump(mode="json")


@alerts_router.get("/policies", summary="List alert rules and configurable policies")
async def list_alert_policies(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
) -> dict[str, Any]:
    svc = _get_service(request)
    policies = svc.list_policies(owner_user_id=principal.user_id)
    return {"items": [p.model_dump(mode="json") for p in policies], "total": len(policies)}


@alerts_router.put("/policies/{policy_id}", summary="Update an alert rule configuration")
async def update_alert_policy(
    policy_id: UUID,
    body: AlertPolicyUpdateRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    pol = await svc.update_policy(
        policy_id=policy_id,
        owner_user_id=principal.user_id,
        req=body,
        is_admin=_is_admin(principal),
        session=session,
    )
    await session.commit()
    return pol.model_dump(mode="json")


@alerts_router.get("/{alert_id}", summary="Get explainable alert details")
async def get_alert_details(
    alert_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    alert = await svc.get_alert(
        alert_id=alert_id,
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin,
        session=session,
    )
    return alert.model_dump(mode="json")


@alerts_router.get("/{alert_id}/history", summary="Get immutable alert lifecycle transition history")
async def get_alert_history(
    alert_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    history = await svc.get_alert_history(
        alert_id=alert_id,
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin,
        session=session,
    )
    return {"items": [h.model_dump(mode="json") for h in history], "total": len(history)}


@alerts_router.post("/{alert_id}/read", summary="Mark alert as read")
async def mark_alert_read(
    alert_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    alert = await svc.mark_read(
        alert_id=alert_id,
        owner_user_id=principal.user_id,
        allow_all=principal.is_super_admin,
        session=session,
    )
    await session.commit()
    return alert.model_dump(mode="json")


@alerts_router.post("/{alert_id}/acknowledge", summary="Acknowledge alert")
async def acknowledge_alert(
    alert_id: UUID,
    request: Request,
    body: AlertActionRequest | None = None,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    alert = await svc.acknowledge_alert(
        alert_id=alert_id,
        owner_user_id=principal.user_id,
        actor=principal.username,
        note=body.note if body else None,
        allow_all=principal.is_super_admin,
        session=session,
    )
    await session.commit()
    return alert.model_dump(mode="json")


@alerts_router.post("/{alert_id}/dismiss", summary="Dismiss alert")
async def dismiss_alert(
    alert_id: UUID,
    request: Request,
    body: AlertActionRequest | None = None,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    alert = await svc.dismiss_alert(
        alert_id=alert_id,
        owner_user_id=principal.user_id,
        actor=principal.username,
        note=body.note if body else None,
        allow_all=principal.is_super_admin,
        session=session,
    )
    await session.commit()
    return alert.model_dump(mode="json")


@alerts_router.post("/{alert_id}/resolve", summary="Resolve alert")
async def resolve_alert(
    alert_id: UUID,
    request: Request,
    body: AlertActionRequest | None = None,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.FLOW_READ)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = _get_service(request)
    alert = await svc.resolve_alert(
        alert_id=alert_id,
        owner_user_id=principal.user_id,
        actor=principal.username,
        note=body.note if body else None,
        allow_all=principal.is_super_admin,
        session=session,
    )
    await session.commit()
    return alert.model_dump(mode="json")


# ------------------------------------------------------------------
# WebSocket Real-Time In-App Push (/api/v1/surveillance/ws)
# ------------------------------------------------------------------
@surveillance_ws_router.websocket("/surveillance/ws")
async def surveillance_websocket(websocket: WebSocket, token: str | None = Query(default=None)) -> None:
    app = websocket.app
    settings = getattr(app.state, "settings", None)
    auth_enabled = bool(getattr(settings, "AUTH_ENABLED", False))
    owner_user_id = _LOCAL_OWNER_UUID

    if auth_enabled:
        if not token or settings is None or getattr(settings, "JWT_SECRET_KEY", None) is None:
            await websocket.close(code=4401)
            return
        try:
            from app.security.tokens import decode_jwt

            payload = decode_jwt(
                token=token,
                secret=settings.JWT_SECRET_KEY.get_secret_value(),
                issuer=settings.JWT_ISSUER,
                audience=settings.JWT_AUDIENCE,
                expected_type="access",
            )
            sub = payload.get("sub")
            if not sub:
                await websocket.close(code=4401)
                return
            owner_user_id = UUID(str(sub))
        except Exception:
            await websocket.close(code=4401)
            return

    svc = getattr(app.state, "surveillance_service", None)
    if svc is None:
        svc = InstitutionalSurveillanceService(
            settings=settings,
            policy_service=getattr(app.state, "data_access_policy_service", None),
            institutional_service=getattr(app.state, "institutional_activity_service", None),
            flow_strength_service=getattr(app.state, "flow_strength_service", None),
            confirmation_service=getattr(app.state, "confirmation_service", None),
            event_backbone=getattr(app.state, "event_backbone_service", None),
        )
        app.state.surveillance_service = svc

    await svc.ws_hub.connect(user_id=owner_user_id, websocket=websocket)
    try:
        await websocket.send_json({"event_type": "CONNECTED", "owner_user_id": str(owner_user_id)})
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_json({"event_type": "PONG"})
    except WebSocketDisconnect:
        await svc.ws_hub.disconnect(user_id=owner_user_id, websocket=websocket)
    except Exception:
        await svc.ws_hub.disconnect(user_id=owner_user_id, websocket=websocket)
