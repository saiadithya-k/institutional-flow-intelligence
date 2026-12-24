"""Tests for centralized configuration validation and error handling."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _base_env() -> dict[str, str]:
    return {
        "APP_ENV": "development",
        "APP_HOST": "0.0.0.0",
        "APP_PORT": "8000",
        "DATABASE_URL": "postgresql+asyncpg://user:pass@localhost:5432/ifi",
        "REDIS_URL": "redis://localhost:6379/0",
        "CORS_ORIGINS": "http://localhost:3000, http://localhost:5173",
        "ENABLE_PAPER_TRADING": "true",
        "ENABLE_LIVE_TRADING": "false",
    }


def test_valid_settings_parse_correctly() -> None:
    """Valid environment values load and normalize as expected."""
    settings = Settings(_env_file=None, **_base_env())

    assert settings.APP_ENV == "development"
    assert settings.APP_PORT == 8000
    assert settings.CORS_ORIGINS == [
        "http://localhost:3000",
        "http://localhost:5173",
    ]
    assert settings.ENABLE_PAPER_TRADING is True
    assert settings.ENABLE_LIVE_TRADING is False
    assert settings.docs_enabled is True
    assert settings.sync_database_url.startswith("postgresql+psycopg://")


def test_production_disables_docs() -> None:
    """Swagger and ReDoc are disabled in production environment."""
    env = _base_env()
    env["APP_ENV"] = "production"
    env["JWT_SECRET_KEY"] = "prod-test-secret-key-at-least-32-characters-long"
    settings = Settings(_env_file=None, **env)

    assert settings.docs_enabled is False


@pytest.mark.parametrize(
    "bad_db_url",
    [
        "",
        "   ",
        "mysql://user:pass@localhost:3306/db",
        "sqlite:///./test.db",
    ],
)
def test_invalid_database_url_rejected(bad_db_url: str) -> None:
    """Empty or non-PostgreSQL DATABASE_URL raises ValidationError."""
    env = _base_env()
    env["DATABASE_URL"] = bad_db_url

    with pytest.raises(ValidationError):
        Settings(_env_file=None, **env)


@pytest.mark.parametrize(
    "bad_redis_url",
    [
        "",
        "   ",
        "http://localhost:6379/0",
        "memcache://localhost:11211",
    ],
)
def test_invalid_redis_url_rejected(bad_redis_url: str) -> None:
    """Empty or non-Redis REDIS_URL raises ValidationError."""
    env = _base_env()
    env["REDIS_URL"] = bad_redis_url

    with pytest.raises(ValidationError):
        Settings(_env_file=None, **env)


def test_live_trading_cannot_be_enabled() -> None:
    """ENABLE_LIVE_TRADING=true is rejected in Milestone 1."""
    env = _base_env()
    env["ENABLE_LIVE_TRADING"] = "true"

    with pytest.raises(ValidationError):
        Settings(_env_file=None, **env)


@pytest.mark.parametrize("bad_port", ["0", "-1", "70000"])
def test_invalid_port_rejected(bad_port: str) -> None:
    """Out-of-range APP_PORT raises ValidationError."""
    env = _base_env()
    env["APP_PORT"] = bad_port

    with pytest.raises(ValidationError):
        Settings(_env_file=None, **env)


def test_invalid_environment_rejected() -> None:
    """Unsupported APP_ENV value raises ValidationError."""
    env = _base_env()
    env["APP_ENV"] = "invalid_env"

    with pytest.raises(ValidationError):
        Settings(_env_file=None, **env)

