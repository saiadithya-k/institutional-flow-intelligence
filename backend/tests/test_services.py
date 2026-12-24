"""Unit tests for database and Redis connectivity check helpers."""

from unittest.mock import AsyncMock, MagicMock

from app.database.redis import check_redis_health
from app.database.session import check_database_health


async def test_check_database_health_success() -> None:
    """check_database_health returns healthy and TimescaleDB version when reachable."""
    ext_result = MagicMock()
    ext_result.scalar_one_or_none.return_value = "2.17.2"

    mock_conn = MagicMock()
    mock_conn.execute = AsyncMock(side_effect=[MagicMock(), ext_result])

    connect_ctx = MagicMock()
    connect_ctx.__aenter__ = AsyncMock(return_value=mock_conn)
    connect_ctx.__aexit__ = AsyncMock(return_value=False)

    mock_engine = MagicMock()
    mock_engine.connect.return_value = connect_ctx

    result = await check_database_health(mock_engine)

    assert result["status"] == "healthy"
    assert result["connected"] is True
    assert result["timescaledb_installed"] is True
    assert result["timescaledb_version"] == "2.17.2"
    assert isinstance(result["latency_ms"], float)


async def test_check_database_health_failure() -> None:
    """check_database_health returns unhealthy with error message on failure."""
    mock_engine = MagicMock()
    mock_engine.connect.side_effect = ConnectionRefusedError("DB refused connection")

    result = await check_database_health(mock_engine)

    assert result["status"] == "unhealthy"
    assert result["connected"] is False
    assert result["timescaledb_installed"] is False
    assert "DB refused connection" in result["error"]


async def test_check_redis_health_success() -> None:
    """check_redis_health returns healthy when PING succeeds."""
    mock_redis = MagicMock()
    mock_redis.ping = AsyncMock(return_value=True)

    result = await check_redis_health(mock_redis)

    assert result["status"] == "healthy"
    assert result["connected"] is True
    assert isinstance(result["latency_ms"], float)


async def test_check_redis_health_failure() -> None:
    """check_redis_health returns unhealthy with error message on failure."""
    mock_redis = MagicMock()
    mock_redis.ping = AsyncMock(side_effect=ConnectionError("Redis unreachable"))

    result = await check_redis_health(mock_redis)

    assert result["status"] == "unhealthy"
    assert result["connected"] is False
    assert "Redis unreachable" in result["error"]

