"""Async Redis client lifecycle and health check utilities."""

import logging
import time
from typing import Any

from fastapi import Request
from redis.asyncio import Redis, from_url

logger = logging.getLogger(__name__)


def create_redis_client(redis_url: str) -> Redis:
    """Create an async Redis client from connection URL."""
    return from_url(
        redis_url,
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=5,
    )


def get_redis_client(request: Request) -> Redis:
    """FastAPI dependency returning the application Redis client."""
    return request.app.state.redis_client


async def check_redis_health(client: Redis) -> dict[str, Any]:
    """Verify Redis connectivity with a PING command."""
    start = time.perf_counter()
    try:
        pong = await client.ping()
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "status": "healthy" if pong else "unhealthy",
            "connected": bool(pong),
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.error("Redis health check failed: %s", exc)
        return {
            "status": "unhealthy",
            "connected": False,
            "latency_ms": latency_ms,
            "error": str(exc),
        }

