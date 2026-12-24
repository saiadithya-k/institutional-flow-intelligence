"""Tests for health and system API endpoints."""

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient


def test_system_info_endpoint(client: TestClient) -> None:
    """GET /api/v1/system/info returns expected non-sensitive metadata."""
    response = client.get("/api/v1/system/info")
    assert response.status_code == 200

    data = response.json()
    assert data["name"] == "Institutional Flow Intelligence"
    assert data["environment"] == "testing"
    assert data["api_prefix"] == "/api/v1"
    assert data["trading_modes"] == {
        "paper_trading_enabled": True,
        "live_trading_enabled": False,
    }
    assert "DATABASE_URL" not in str(data)
    assert "REDIS_URL" not in str(data)


def test_health_endpoint_all_healthy(client: TestClient) -> None:
    """GET /api/v1/health returns 200 when app and all dependencies are healthy."""
    db_ok = {
        "status": "healthy",
        "connected": True,
        "timescaledb_installed": True,
        "timescaledb_version": "2.17.2",
        "latency_ms": 1.5,
    }
    redis_ok = {
        "status": "healthy",
        "connected": True,
        "latency_ms": 0.4,
    }

    with (
        patch(
            "app.services.health_service.check_database_health",
            new=AsyncMock(return_value=db_ok),
        ),
        patch(
            "app.services.health_service.check_redis_health",
            new=AsyncMock(return_value=redis_ok),
        ),
    ):
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["application"]["status"] == "healthy"
    assert data["dependencies"]["database"]["status"] == "healthy"
    assert data["dependencies"]["database"]["timescaledb_installed"] is True
    assert data["dependencies"]["redis"]["status"] == "healthy"


def test_health_endpoint_distinguishes_degraded_dependency(client: TestClient) -> None:
    """GET /api/v1/health returns 503 with healthy application when a dependency fails."""
    db_ok = {
        "status": "healthy",
        "connected": True,
        "timescaledb_installed": True,
        "timescaledb_version": "2.17.2",
        "latency_ms": 1.2,
    }
    redis_down = {
        "status": "unhealthy",
        "connected": False,
        "latency_ms": 5.0,
        "error": "Connection refused",
    }

    with (
        patch(
            "app.services.health_service.check_database_health",
            new=AsyncMock(return_value=db_ok),
        ),
        patch(
            "app.services.health_service.check_redis_health",
            new=AsyncMock(return_value=redis_down),
        ),
    ):
        response = client.get("/api/v1/health")

    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "degraded"
    assert data["application"]["status"] == "healthy"
    assert data["dependencies"]["database"]["status"] == "healthy"
    assert data["dependencies"]["redis"]["status"] == "unhealthy"
    assert data["dependencies"]["redis"]["error"] == "Connection refused"


def test_database_health_endpoint_healthy_and_unhealthy(client: TestClient) -> None:
    """GET /api/v1/health/database reflects PostgreSQL/TimescaleDB status."""
    with patch(
        "app.services.health_service.check_database_health",
        new=AsyncMock(
            return_value={
                "status": "healthy",
                "connected": True,
                "timescaledb_installed": True,
                "timescaledb_version": "2.17.2",
                "latency_ms": 2.1,
            }
        ),
    ):
        ok_resp = client.get("/api/v1/health/database")
    assert ok_resp.status_code == 200
    assert ok_resp.json()["timescaledb_version"] == "2.17.2"

    with patch(
        "app.services.health_service.check_database_health",
        new=AsyncMock(
            return_value={
                "status": "unhealthy",
                "connected": False,
                "timescaledb_installed": False,
                "timescaledb_version": None,
                "latency_ms": 10.0,
                "error": "timeout",
            }
        ),
    ):
        err_resp = client.get("/api/v1/health/database")
    assert err_resp.status_code == 503
    assert err_resp.json()["connected"] is False


def test_redis_health_endpoint_healthy_and_unhealthy(client: TestClient) -> None:
    """GET /api/v1/health/redis reflects Redis connectivity status."""
    with patch(
        "app.services.health_service.check_redis_health",
        new=AsyncMock(
            return_value={
                "status": "healthy",
                "connected": True,
                "latency_ms": 0.5,
            }
        ),
    ):
        ok_resp = client.get("/api/v1/health/redis")
    assert ok_resp.status_code == 200
    assert ok_resp.json()["connected"] is True

    with patch(
        "app.services.health_service.check_redis_health",
        new=AsyncMock(
            return_value={
                "status": "unhealthy",
                "connected": False,
                "latency_ms": 5.0,
                "error": "connection error",
            }
        ),
    ):
        err_resp = client.get("/api/v1/health/redis")
    assert err_resp.status_code == 503
    assert err_resp.json()["connected"] is False

