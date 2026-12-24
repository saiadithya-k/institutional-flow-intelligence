"""Conversion service and /api/v1/fx API endpoint tests for M2.2.2."""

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
from app.main import create_app
from app.market_data.fx.ingestion import FxEventPublisher
from app.market_data.fx.models import FxCurrency, FxReferenceRate, FxSyncRun
from app.market_data.providers.frankfurter.client import FrankfurterClient
from app.market_data.providers.frankfurter.provider import FrankfurterProvider
from tests.conftest import make_test_policy_service

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)


async def test_fx_event_publisher_handles_redis_outage() -> None:
    """FxEventPublisher publishes to Redis Streams and degrades cleanly on outage."""
    failing = AsyncMock()
    failing.xadd = AsyncMock(side_effect=ConnectionError("Redis offline"))
    pub = FxEventPublisher(
        failing,
        max_retries=0,
        policy_service=make_test_policy_service(),
    )
    res = await pub.publish(
        event_type=EventType.FX_RATE_VALIDATED,
        correlation_id="c1",
        payload={"pair": "USD/INR"},
    )
    assert res is None
    assert pub.failed_count == 1


@pytest.fixture
async def fx_api_client() -> TestClient:
    """Yield TestClient with mocked Frankfurter transport and PostgreSQL cleanup."""

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/v2/currencies":
            return httpx.Response(
                200,
                json=[
                    {"iso_code": "USD", "iso_numeric": 840, "name": "United States Dollar", "symbol": "$", "type": "fiat"},
                    {"iso_code": "INR", "iso_numeric": 356, "name": "Indian Rupee", "symbol": "₹", "type": "fiat"},
                ],
            )
        if p == "/v2/providers":
            return httpx.Response(
                200,
                json=[{"key": "ECB", "name": "European Central Bank", "country_code": "EU"}],
            )
        if p == "/v2/coverage":
            return httpx.Response(
                200,
                json={"base": "EUR", "quotes": None, "providers": None, "start_date": "1999-01-01", "end_date": "2026-12-10"},
            )
        if p == "/v2/rates":
            return httpx.Response(
                200,
                json=[
                    {
                        "date": "2026-12-09",
                        "base": "USD",
                        "quote": "INR",
                        "rate": 92.44,
                        "providers": [{"key": "ECB", "date": "2026-12-09", "rate": 92.50}],
                    }
                ],
            )
        return httpx.Response(404, json={})

    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
        FRANKFURTER_ENABLED=True,
        FRANKFURTER_INITIAL_QUOTE_CURRENCIES=["INR"],
    )
    app = create_app(settings=settings)
    mock_http = httpx.AsyncClient(
        base_url="https://api.frankfurter.dev",
        transport=httpx.MockTransport(handler),
    )

    with TestClient(app) as client:
        app.state.frankfurter_provider = FrankfurterProvider(
            settings=settings, client=FrankfurterClient(http_client=mock_http)
        )
        yield client

    await mock_http.aclose()

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await session.execute(delete(FxReferenceRate))
        await session.execute(delete(FxSyncRun))
        await session.execute(delete(FxCurrency))
        await session.commit()
    await engine.dispose()


def test_fx_api_sync_query_and_conversion_flow(fx_api_client: TestClient) -> None:
    """Verify sync, currencies, latest/history/pair, coverage, providers, and conversion."""
    cov = fx_api_client.get("/api/v1/fx/coverage")
    assert cov.status_code == 200
    assert cov.json()["start_date"] == "1999-01-01"

    prov = fx_api_client.get("/api/v1/fx/providers?include_upstream=true")
    assert prov.status_code == 200
    assert prov.json()["upstream_providers"][0]["key"] == "ECB"

    sync = fx_api_client.post(
        "/api/v1/fx/sync",
        json={
            "refresh_currencies": True,
            "base_currency": "USD",
            "quote_currencies": ["INR"],
            "from_date": "2026-12-08",
            "to_date": "2026-12-10",
            "expand_providers": True,
        },
    )
    assert sync.status_code == 201
    run_id = sync.json()["id"]
    assert sync.json()["rates_inserted"] == 1

    currencies = fx_api_client.get("/api/v1/fx/currencies")
    assert currencies.status_code == 200
    assert {c["currency_code"] for c in currencies.json()} == {"USD", "INR"}

    latest = fx_api_client.get("/api/v1/fx/rates/latest?base_currency=USD&quotes=INR")
    assert latest.status_code == 200
    assert Decimal(str(latest.json()[0]["rate"])) == Decimal("92.44")

    history = fx_api_client.get("/api/v1/fx/rates/history?base_currency=USD&quote_currency=INR")
    assert history.status_code == 200
    assert history.json()["total"] == 1

    pair = fx_api_client.get("/api/v1/fx/rates/USD/INR?as_of_date=2026-12-10")
    assert pair.status_code == 200
    assert pair.json()["rate_date"] == "2026-12-09"

    # Direct conversion USD -> INR (as-of Dec 10 using Dec 9 observation -> age 1 day)
    conv_direct = fx_api_client.post(
        "/api/v1/fx/convert",
        json={"amount": "100", "from_currency": "USD", "to_currency": "INR", "as_of_date": "2026-12-10"},
    )
    assert conv_direct.status_code == 200
    d = conv_direct.json()
    assert Decimal(d["converted_amount"]) == Decimal("9244.00000000")
    assert d["observation_age_days"] == 1
    assert d["is_derived_inverse"] is False
    assert d["is_executable_quote"] is False

    # Derived inverse conversion INR -> USD
    conv_inv = fx_api_client.post(
        "/api/v1/fx/convert",
        json={"amount": "92.44", "from_currency": "INR", "to_currency": "USD", "as_of_date": "2026-12-10"},
    )
    assert conv_inv.status_code == 200
    inv = conv_inv.json()
    assert inv["is_derived_inverse"] is True
    assert inv["original_pair"] == "USD/INR"

    # Missing pair returns 404
    missing = fx_api_client.post(
        "/api/v1/fx/convert",
        json={"amount": "100", "from_currency": "USD", "to_currency": "CHF", "as_of_date": "2026-12-10"},
    )
    assert missing.status_code == 404

    # Invalid currency code & invalid date range return 422
    assert fx_api_client.get("/api/v1/fx/rates/BAD!/INR").status_code == 422
    assert (
        fx_api_client.get(
            "/api/v1/fx/rates/history?from_date=2026-12-10&to_date=2026-12-01"
        ).status_code
        == 422
    )

    runs = fx_api_client.get("/api/v1/fx/sync-runs")
    assert runs.status_code == 200
    assert fx_api_client.get(f"/api/v1/fx/sync-runs/{run_id}").status_code == 200

