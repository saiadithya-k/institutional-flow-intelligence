"""Health check response schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class ApplicationHealth(BaseModel):
    """Status of the FastAPI application process itself."""

    name: str
    version: str
    environment: str
    status: Literal["healthy"]


class DatabaseHealth(BaseModel):
    """Connectivity and TimescaleDB status for PostgreSQL."""

    status: Literal["healthy", "unhealthy"]
    connected: bool
    timescaledb_installed: bool
    timescaledb_version: str | None = None
    latency_ms: float
    error: str | None = None


class RedisHealth(BaseModel):
    """Connectivity status for Redis."""

    status: Literal["healthy", "unhealthy"]
    connected: bool
    latency_ms: float
    error: str | None = None


class DependencyHealthMap(BaseModel):
    """Health status of external backing services."""

    database: DatabaseHealth
    redis: RedisHealth


class SystemHealthResponse(BaseModel):
    """Combined health response distinguishing app and dependency health."""

    status: Literal["healthy", "degraded"]
    application: ApplicationHealth
    dependencies: DependencyHealthMap
    timestamp: datetime


class DatabaseHealthResponse(DatabaseHealth):
    """Response for the database-specific health endpoint."""

    timestamp: datetime


class RedisHealthResponse(RedisHealth):
    """Response for the Redis-specific health endpoint."""

    timestamp: datetime

