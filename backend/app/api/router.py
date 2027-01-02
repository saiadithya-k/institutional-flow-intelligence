"""Versioned API v1 router aggregation with M3.8 RBAC protection."""

from fastapi import APIRouter, Depends

from app.api.routes.events_system import router as events_system_router
from app.api.routes.health import router as health_router
from app.api.routes.monitoring import router as monitoring_router
from app.api.routes.system import router as system_router
from app.backtesting.routes import router as backtesting_router
from app.entitlements.api.routes import router as entitlements_router
from app.fundamental.api.routes import router as fundamentals_router
from app.intelligence.routes import router as intelligence_router
from app.macro.api.routes import router as macro_router
from app.market_data.api.aggregation_routes import router as aggregation_router
from app.market_data.api.binance_routes import router as binance_market_data_router
from app.market_data.api.confirmation_routes import router as confirmation_router
from app.market_data.api.flow_routes import router as flow_router
from app.market_data.api.flow_strength_routes import router as flow_strength_router
from app.market_data.api.institutional_routes import router as institutional_router
from app.market_data.api.leaderboard_routes import router as leaderboard_router
from app.global_terminal.routes import router as global_terminal_router
from app.market_data.api.live_quotes_routes import router as live_quotes_router
from app.market_data.api.orchestration_routes import router as orchestration_router
from app.market_data.api.provider_routes import router as equity_providers_router
from app.market_data.api.quality_routes import router as quality_router
from app.market_data.api.replay_routes import router as replay_router
from app.market_data.api.routes import router as instruments_router
from app.market_data.api.scheduler_routes import router as scheduler_router
from app.market_data.api.signal_routes import router as signal_router
from app.market_data.api.upstox_routes import router as upstox_router
from app.market_data.fx.api.routes import router as fx_router
from app.paper_trading.api import router as paper_trading_router
from app.research.routes import router as research_router
from app.risk.api import router as risk_router
from app.sec_edgar.api.routes import router as sec_router
from app.security.dependencies import require_permission
from app.security.enums import PermissionCode
from app.security.routes import admin_router, auth_router

_MONITORING_DEP = [Depends(require_permission(PermissionCode.MONITORING_READ))]
_MARKET_DEP = [Depends(require_permission(PermissionCode.MARKET_READ))]
_FLOW_DEP = [Depends(require_permission(PermissionCode.FLOW_READ))]
_FUND_DEP = [Depends(require_permission(PermissionCode.FUNDAMENTALS_READ))]

api_v1_router = APIRouter()

# Public health probes & authentication endpoints
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(admin_router)

# Role/permission-protected operational & system routes
api_v1_router.include_router(system_router, dependencies=_MONITORING_DEP)
api_v1_router.include_router(events_system_router, dependencies=_MONITORING_DEP)
api_v1_router.include_router(monitoring_router, dependencies=_MONITORING_DEP)
api_v1_router.include_router(orchestration_router, dependencies=_MONITORING_DEP)
api_v1_router.include_router(scheduler_router, dependencies=_MONITORING_DEP)
api_v1_router.include_router(replay_router, dependencies=_MONITORING_DEP)

# Market data & provider routes
api_v1_router.include_router(instruments_router, dependencies=_MARKET_DEP)
api_v1_router.include_router(binance_market_data_router, dependencies=_MARKET_DEP)
api_v1_router.include_router(live_quotes_router, dependencies=_MARKET_DEP)
api_v1_router.include_router(global_terminal_router, dependencies=_MARKET_DEP)
api_v1_router.include_router(equity_providers_router, dependencies=_MARKET_DEP)
api_v1_router.include_router(fx_router, dependencies=_MARKET_DEP)
api_v1_router.include_router(sec_router, dependencies=_MARKET_DEP)
api_v1_router.include_router(macro_router, dependencies=_MARKET_DEP)
api_v1_router.include_router(entitlements_router, dependencies=_MARKET_DEP)
api_v1_router.include_router(upstox_router, dependencies=_MARKET_DEP)
api_v1_router.include_router(quality_router, dependencies=_MARKET_DEP)

# Institutional flow routes
api_v1_router.include_router(flow_router, dependencies=_FLOW_DEP)
api_v1_router.include_router(flow_strength_router, dependencies=_FLOW_DEP)
api_v1_router.include_router(confirmation_router, dependencies=_FLOW_DEP)
api_v1_router.include_router(aggregation_router, dependencies=_FLOW_DEP)
api_v1_router.include_router(leaderboard_router, dependencies=_FLOW_DEP)
api_v1_router.include_router(signal_router, dependencies=_FLOW_DEP)
api_v1_router.include_router(institutional_router, dependencies=_FLOW_DEP)

# Fundamental intelligence routes
api_v1_router.include_router(fundamentals_router, dependencies=_FUND_DEP)

api_v1_router.include_router(intelligence_router)

# Per-route RBAC + server-side ownership routes
api_v1_router.include_router(risk_router)
api_v1_router.include_router(paper_trading_router)
api_v1_router.include_router(backtesting_router)
api_v1_router.include_router(research_router)

# Additive Institutional Activity Surveillance & In-App Alert routes
from app.surveillance.routes import alerts_router, surveillance_router, surveillance_ws_router

api_v1_router.include_router(surveillance_router)
api_v1_router.include_router(alerts_router)
api_v1_router.include_router(surveillance_ws_router)
