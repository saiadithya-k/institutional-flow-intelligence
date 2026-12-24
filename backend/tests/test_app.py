"""Tests for FastAPI application startup, lifecycle, CORS, and exception handling."""

from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import DependencyUnavailableError
from app.main import create_app


def test_app_lifespan_initializes_and_closes_resources(
    test_settings: Settings,
) -> None:
    """Lifespan creates DB engine and Redis client on startup and disposes on shutdown."""
    mock_engine = MagicMock()
    mock_engine.dispose = AsyncMock()
    mock_redis = MagicMock()
    mock_redis.aclose = AsyncMock()

    with (
        patch("app.main.create_db_engine", return_value=mock_engine) as p_engine,
        patch("app.main.create_session_factory", return_value=MagicMock()) as p_session,
        patch("app.main.create_redis_client", return_value=mock_redis) as p_redis,
    ):
        app = create_app(settings=test_settings)
        with TestClient(app) as client:
            assert app.state.db_engine is mock_engine
            assert app.state.redis_client is mock_redis
            response = client.get("/api/v1/system/info")
            assert response.status_code == 200

        p_engine.assert_called_once_with(test_settings.DATABASE_URL)
        p_session.assert_called_once_with(mock_engine)
        p_redis.assert_called_once_with(test_settings.REDIS_URL)
        mock_redis.aclose.assert_awaited_once()
        mock_engine.dispose.assert_awaited_once()


def test_custom_exception_handler_returns_structured_json(
    test_settings: Settings,
) -> None:
    """IFIException subclasses return consistent structured error payloads."""
    app = create_app(settings=test_settings)

    @app.get("/api/v1/test-error")
    async def trigger_error() -> None:
        raise DependencyUnavailableError("PostgreSQL", details={"reason": "timeout"})

    with TestClient(app) as client:
        response = client.get("/api/v1/test-error")

    assert response.status_code == 503
    payload = response.json()
    assert payload == {
        "error": {
            "code": "dependency_unavailable",
            "message": "PostgreSQL is currently unavailable.",
            "details": {"reason": "timeout"},
        }
    }


def test_swagger_docs_available_in_non_production(client: TestClient) -> None:
    """OpenAPI schema and Swagger UI are served when docs are enabled."""
    openapi_resp = client.get("/api/v1/openapi.json")
    assert openapi_resp.status_code == 200
    assert openapi_resp.json()["info"]["title"] == "Institutional Flow Intelligence"

    docs_resp = client.get("/docs")
    assert docs_resp.status_code == 200


def test_cors_headers_present_for_allowed_origin(client: TestClient) -> None:
    """Configured CORS origins receive Access-Control-Allow-Origin headers."""
    response = client.options(
        "/api/v1/system/info",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"

