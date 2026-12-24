"""Health check API routes."""

from fastapi import APIRouter, Request, Response, status

from app.schemas.health import (
    DatabaseHealthResponse,
    RedisHealthResponse,
    SystemHealthResponse,
)
from app.services.health_service import (
    get_database_health,
    get_redis_health,
    get_system_health,
)

router = APIRouter(prefix="/health", tags=["Health"])


@router.get(
    "",
    response_model=SystemHealthResponse,
    summary="Application and dependency health check",
    responses={
        status.HTTP_200_OK: {"description": "Application and all dependencies are healthy"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "description": "Application is running, but one or more dependencies are unhealthy"
        },
    },
)
async def health_check(request: Request, response: Response) -> SystemHealthResponse:
    """Check application health separately from database and Redis dependency health."""
    result = await get_system_health(
        settings=request.app.state.settings,
        db_engine=request.app.state.db_engine,
        redis_client=request.app.state.redis_client,
    )
    if result.status != "healthy":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result


@router.get(
    "/database",
    response_model=DatabaseHealthResponse,
    summary="PostgreSQL and TimescaleDB health check",
    responses={
        status.HTTP_200_OK: {"description": "Database is reachable"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Database is unreachable"},
    },
)
async def database_health_check(
    request: Request, response: Response
) -> DatabaseHealthResponse:
    """Verify PostgreSQL connectivity and TimescaleDB extension availability."""
    result = await get_database_health(request.app.state.db_engine)
    if result.status != "healthy":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result


@router.get(
    "/redis",
    response_model=RedisHealthResponse,
    summary="Redis health check",
    responses={
        status.HTTP_200_OK: {"description": "Redis is reachable"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Redis is unreachable"},
    },
)
async def redis_health_check(
    request: Request, response: Response
) -> RedisHealthResponse:
    """Verify Redis connectivity."""
    result = await get_redis_health(request.app.state.redis_client)
    if result.status != "healthy":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result

