"""Health check orchestration service."""

import asyncio
from datetime import datetime, timezone

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.database.redis import check_redis_health
from app.database.session import check_database_health
from app.schemas.health import (
    ApplicationHealth,
    DatabaseHealth,
    DatabaseHealthResponse,
    DependencyHealthMap,
    RedisHealth,
    RedisHealthResponse,
    SystemHealthResponse,
)


async def get_system_health(
    settings: Settings,
    db_engine: AsyncEngine,
    redis_client: Redis,
) -> SystemHealthResponse:
    """Evaluate application and dependency health concurrently."""
    db_raw, redis_raw = await asyncio.gather(
        check_database_health(db_engine),
        check_redis_health(redis_client),
    )

    db_health = DatabaseHealth(**db_raw)
    redis_health = RedisHealth(**redis_raw)
    all_healthy = db_health.status == "healthy" and redis_health.status == "healthy"

    return SystemHealthResponse(
        status="healthy" if all_healthy else "degraded",
        application=ApplicationHealth(
            name=settings.PROJECT_NAME,
            version=settings.PROJECT_VERSION,
            environment=settings.APP_ENV,
            status="healthy",
        ),
        dependencies=DependencyHealthMap(
            database=db_health,
            redis=redis_health,
        ),
        timestamp=datetime.now(timezone.utc),
    )


async def get_database_health(db_engine: AsyncEngine) -> DatabaseHealthResponse:
    """Return PostgreSQL and TimescaleDB health status."""
    db_raw = await check_database_health(db_engine)
    return DatabaseHealthResponse(
        **db_raw,
        timestamp=datetime.now(timezone.utc),
    )


async def get_redis_health(redis_client: Redis) -> RedisHealthResponse:
    """Return Redis health status."""
    redis_raw = await check_redis_health(redis_client)
    return RedisHealthResponse(
        **redis_raw,
        timestamp=datetime.now(timezone.utc),
    )

