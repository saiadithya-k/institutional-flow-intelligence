"""Async SQLAlchemy engine, session management, and PostgreSQL/TimescaleDB health checks."""

import logging
import time
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

logger = logging.getLogger(__name__)


def create_db_engine(database_url: str) -> AsyncEngine:
    """Create an async SQLAlchemy engine."""
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to the given engine."""
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.db_session_factory
    async with session_factory() as session:
        yield session


async def check_database_health(engine: AsyncEngine) -> dict[str, Any]:
    """Verify PostgreSQL connectivity and TimescaleDB extension availability."""
    start = time.perf_counter()
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            ext_result = await conn.execute(
                text(
                    "SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'"
                )
            )
            timescaledb_version = ext_result.scalar_one_or_none()

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "status": "healthy",
            "connected": True,
            "timescaledb_installed": timescaledb_version is not None,
            "timescaledb_version": timescaledb_version,
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.error("Database health check failed: %s", exc)
        return {
            "status": "unhealthy",
            "connected": False,
            "timescaledb_installed": False,
            "timescaledb_version": None,
            "latency_ms": latency_ms,
            "error": str(exc),
        }

