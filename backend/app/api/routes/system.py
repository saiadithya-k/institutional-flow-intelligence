"""System information API routes."""

import platform

from fastapi import APIRouter, Request

from app.schemas.system import SystemInfoResponse, TradingModeFlags

router = APIRouter(prefix="/system", tags=["System"])


@router.get(
    "/info",
    response_model=SystemInfoResponse,
    summary="System metadata and configuration flags",
)
async def system_info(request: Request) -> SystemInfoResponse:
    """Return non-sensitive platform and runtime metadata."""
    settings = request.app.state.settings
    return SystemInfoResponse(
        name=settings.PROJECT_NAME,
        version=settings.PROJECT_VERSION,
        environment=settings.APP_ENV,
        api_prefix=settings.API_V1_PREFIX,
        python_version=platform.python_version(),
        trading_modes=TradingModeFlags(
            paper_trading_enabled=settings.ENABLE_PAPER_TRADING,
            live_trading_enabled=settings.ENABLE_LIVE_TRADING,
        ),
        docs_enabled=settings.docs_enabled,
    )

