"""Derived metrics, /api/v1/macro API, Redis, and security tests for M2.2.3."""

from datetime import date
from decimal import Decimal
import os
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent_framework.events import EventType
from app.core.config import Settings
from app.macro.derived import MacroDerivedMetricsService
from app.macro.ingestion import MacroEventPublisher
from app.macro.models import (
    MacroObservation,
    MacroObservationRevision,
    MacroSeries,
    MacroSyncRun,
)
from app.main import create_app
from app.market_data.providers.fred.client import FredClient
from app.market_data.providers.fred.provider import FredProvider
from tests.conftest import make_test_policy_service

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)


async def test_macro_event_publisher_handles_redis_outage_and_excludes_key() -> None:
    """MacroEventPublisher degrades cleanly when Redis is down."""
    failing = AsyncMock()
    failing.xadd = AsyncMock(side_effect=ConnectionError("Redis down"))
    pub = MacroEventPublisher(
        failing,
        max_retries=0,
        policy_service=make_test_policy_service(["FRED"]),
    )
    res = await pub.publish(
        event_type=EventType.MACRO_OBSERVATION_RECEIVED,
        correlation_id="m1",
        payload={"series_id": "DFF", "value": "4.33"},
    )
    assert res is None
    assert pub.failed_count == 1


@pytest.fixture
async def macro_api_client() -> TestClient:
    """Yield TestClient with mocked FRED HTTP transport and PostgreSQL cleanup."""
    series_map = {
        "DGS10": ("10-Year Treasury", "Daily", "D", "Percent", "%"),
        "DGS2": ("2-Year Treasury", "Daily", "D", "Percent", "%"),
        "CPIAUCSL": ("CPI All Urban", "Monthly", "M", "Index 1982-1984=100", "Index"),
        "GDPC1": ("Real GDP", "Quarterly", "Q", "Billions of Chained 2017 Dollars", "Bil. $"),
    }
    obs_map = {
        "DGS10": [{"date": "2026-12-09", "value": "4.25"}],
        "DGS2": [{"date": "2026-12-09", "value": "4.05"}],
        "CPIAUCSL": [
            {"date": "2025-11-01", "value": "310.0"},
            {"date": "2026-11-01", "value": "319.3"},
        ],
        "GDPC1": [
            {"date": "2026-04-01", "value": "20000.0"},
            {"date": "2026-07-01", "value": "20200.0"},
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        sid = request.url.params.get("series_id", "")
        if p == "/fred/series" and sid in series_map:
            t, f, fs, u, us = series_map[sid]
            return httpx.Response(
                200,
                json={
                    "seriess": [
                        {
                            "id": sid,
                            "title": t,
                            "frequency": f,
                            "frequency_short": fs,
                            "units": u,
                            "units_short": us,
                            "seasonal_adjustment": "SA",
                            "seasonal_adjustment_short": "SA",
                        }
                    ]
                },
            )
        if p == "/fred/series/observations" and sid in obs_map:
            return httpx.Response(
                200,
                json={
                    "realtime_start": "2026-12-10",
                    "realtime_end": "2026-12-10",
                    "count": len(obs_map[sid]),
                    "observations": obs_map[sid],
                },
            )
        if p == "/fred/releases":
            return httpx.Response(200, json={"releases": [{"id": 10, "name": "CPI"}]})
        if p == "/fred/series/search":
            return httpx.Response(200, json={"seriess": []})
        if p == "/fred/series/vintagedates":
            return httpx.Response(200, json={"vintage_dates": ["2026-12-10"]})
        return httpx.Response(404, json={})

    secret = "secret_fred_api_key_do_not_leak"
    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
        FRED_ENABLED=True,
        FRED_API_KEY=secret,
        FRED_INITIAL_SERIES=["DGS10", "DGS2", "CPIAUCSL", "GDPC1"],
    )
    app = create_app(settings=settings)
    mock_http = httpx.AsyncClient(
        base_url="https://api.stlouisfed.org/fred",
        transport=httpx.MockTransport(handler),
    )

    with TestClient(app) as client:
        app.state.fred_provider = FredProvider(
            settings=settings, client=FredClient(api_key=secret, http_client=mock_http)
        )
        app.state.data_access_policy_service = make_test_policy_service(["FRED"])
        yield client

    await mock_http.aclose()

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await session.execute(delete(MacroObservationRevision))
        await session.execute(delete(MacroObservation))
        await session.execute(delete(MacroSyncRun))
        await session.execute(delete(MacroSeries))
        await session.commit()
    await engine.dispose()


def test_macro_api_sync_derived_metrics_and_security(macro_api_client: TestClient) -> None:
    """Verify macro endpoints, derived metrics, and zero secret exposure."""
    secret = "secret_fred_api_key_do_not_leak"

    health = macro_api_client.get("/api/v1/macro/health")
    assert health.status_code == 200
    assert health.json()["healthy"] is True
    assert secret not in health.text

    prov = macro_api_client.get("/api/v1/macro/providers")
    assert prov.status_code == 200
    assert secret not in prov.text

    openapi = macro_api_client.get("/api/v1/openapi.json")
    assert openapi.status_code == 200
    assert secret not in openapi.text

    sync = macro_api_client.post("/api/v1/macro/sync", json={})
    assert sync.status_code == 201
    assert sync.json()["records_inserted"] == 6

    series = macro_api_client.get("/api/v1/macro/series")
    assert series.status_code == 200
    assert len(series.json()) == 4

    obs = macro_api_client.get("/api/v1/macro/series/DGS10/observations")
    assert obs.status_code == 200
    assert obs.json()["total"] == 1

    latest = macro_api_client.get("/api/v1/macro/series/DGS10/latest")
    assert latest.status_code == 200
    assert Decimal(str(latest.json()["value"])) == Decimal("4.25")

    derived = macro_api_client.get("/api/v1/macro/derived-metrics")
    assert derived.status_code == 200
    dm = derived.json()
    assert Decimal(str(dm["yield_curve_spread_10y_2y"][0]["value"])) == Decimal("0.2000")
    assert Decimal(str(dm["cpi_yoy_pct"][0]["value"])) == Decimal("3.0000")
    assert Decimal(str(dm["gdp_qoq_growth_pct"][0]["value"])) == Decimal("1.0000")
    assert dm["yield_curve_spread_10y_2y"][0]["is_calculated"] is True

    vintages = macro_api_client.get("/api/v1/macro/series/DGS10/vintages?include_upstream=true")
    assert vintages.status_code == 200
    assert vintages.json()["upstream_vintage_dates"] == ["2026-12-10"]

    assert macro_api_client.get("/api/v1/macro/series/NO_SUCH").status_code == 404
    assert macro_api_client.get("/api/v1/macro/series/search?q=cpi").status_code == 200
    assert macro_api_client.get("/api/v1/macro/releases").status_code == 200
    assert macro_api_client.get("/api/v1/macro/sync-runs").status_code == 200

