"""Shared pytest fixtures for isolated unit and API tests."""

import os
from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Ensure module-level app import has valid test configuration
os.environ.setdefault("APP_ENV", "testing")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://test_user:test_pass@localhost:5432/test_db",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
# Database tests write and delete rows, and their own default is the real ifi_db. Keep them off it.
# Create this database once, add the timescaledb extension, and run `alembic upgrade head` on it.
os.environ.setdefault(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_pipeline_test",
)
os.environ.setdefault("IFI_TEST_REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("CORS_ORIGINS", "http://localhost:3000")
os.environ.setdefault("ENABLE_PAPER_TRADING", "true")
os.environ.setdefault("ENABLE_LIVE_TRADING", "false")

from app.core.config import Settings  # noqa: E402
from app.entitlements.enums import AuthorizationStatus  # noqa: E402
from app.entitlements.policy import DataAccessPolicyService  # noqa: E402
from app.entitlements.registry import (  # noqa: E402
    ProviderEntitlementRegistry,
    seed_default_entitlements,
)
from app.main import create_app  # noqa: E402
from app.security.dependencies import get_current_user  # noqa: E402
from app.security.enums import PermissionCode, UserStatus  # noqa: E402
from app.security.schemas import AuthenticatedPrincipal  # noqa: E402
from uuid import UUID  # noqa: E402


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "real_auth: disable legacy test principal override and test real JWT/RBAC enforcement.",
    )


async def _legacy_test_principal() -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(
        user_id=UUID("00000000-0000-0000-0000-000000000001"),
        email="legacy-test@ifi.local",
        username="legacy-test",
        status=UserStatus.ACTIVE,
        is_super_admin=True,
        roles=["SUPER_ADMIN"],
        permissions={p.value for p in PermissionCode},
    )


@pytest.fixture(autouse=True)
def _legacy_auth_override_for_pre_m38_tests(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Allow pre-M3.8 API tests without JWTs to run while M3.8 real_auth tests enforce full auth."""
    if request.node.get_closest_marker("real_auth") is not None:
        return
    orig_init = FastAPI.__init__

    def _patched_init(self: FastAPI, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
        orig_init(self, *args, **kwargs)
        self.dependency_overrides[get_current_user] = _legacy_test_principal

    monkeypatch.setattr(FastAPI, "__init__", _patched_init)


def make_test_policy_service(approved_providers: list[str] | None = None) -> DataAccessPolicyService:
    """Create a synthetic test-only DataAccessPolicyService with explicit test approvals."""
    registry = seed_default_entitlements(ProviderEntitlementRegistry())
    for code in approved_providers or []:
        existing = registry.get(code)
        if existing is not None:
            registry.register(
                existing.model_copy(
                    update={
                        "authorization_status": AuthorizationStatus.APPROVED,
                        "allowed_team_display": True,
                        "allowed_derived_team_display": True,
                    }
                ),
                actor="pytest_fixture",
                reason="Explicit synthetic test approval.",
                replace=True,
            )
    return DataAccessPolicyService(registry)


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated Settings instance for tests."""
    return Settings(
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://test_user:test_pass@localhost:5432/test_db",
        REDIS_URL="redis://localhost:6379/0",
        CORS_ORIGINS="http://localhost:3000,http://localhost:5173",
        ENABLE_PAPER_TRADING=True,
        ENABLE_LIVE_TRADING=False,
    )


@pytest.fixture
def app(test_settings: Settings) -> FastAPI:
    """Create a fresh FastAPI application instance for testing."""
    return create_app(settings=test_settings)


@pytest.fixture
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    """Provide a TestClient with lifespan startup/shutdown executed."""
    with TestClient(app) as test_client:
        yield test_client

