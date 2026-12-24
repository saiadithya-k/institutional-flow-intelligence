"""API tests for /api/v1/instruments endpoints."""

import os

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.main import create_app
from app.market_data.domain.enums import AssetClass, Market
from app.market_data.instruments.models import (
    Exchange,
    Instrument,
    InstrumentDiscoveryRun,
    ProviderInstrumentMapping,
)
from app.market_data.providers.base import MarketDataProvider
from app.market_data.providers.contracts import (
    DiscoveredInstrumentRecord,
    InstrumentDiscoveryPage,
    InstrumentDiscoveryRequest,
    InstrumentMetadataRequest,
    ProviderCapability,
    ProviderHealthInfo,
)
from app.market_data.providers.registry import ProviderRegistry

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)


class ApiSyntheticProvider(MarketDataProvider):
    """Synthetic provider for API integration tests."""

    @property
    def provider_code(self) -> str:
        return "api_synth"

    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_code="api_synth",
            provider_name="API Synthetic Provider",
            supported_markets=[Market.UNITED_STATES],
            supported_exchanges=["NASDAQ"],
        )

    async def health_check(self) -> ProviderHealthInfo:
        return ProviderHealthInfo(provider_code="api_synth", healthy=True)

    async def discover_instruments(
        self, request: InstrumentDiscoveryRequest
    ) -> InstrumentDiscoveryPage:
        return InstrumentDiscoveryPage(
            records=[
                DiscoveredInstrumentRecord(
                    provider_instrument_id="api-syn-1",
                    provider_symbol="SYNAAPL",
                    exchange_code="NASDAQ",
                    market=Market.UNITED_STATES,
                    asset_class=AssetClass.EQUITY,
                    symbol="SYNAAPL",
                    trading_symbol="SYNAAPL",
                    name="Synthetic Apple",
                    currency="USD",
                ),
                DiscoveredInstrumentRecord(
                    provider_instrument_id="api-syn-2",
                    provider_symbol="SYNMSFT",
                    exchange_code="NASDAQ",
                    market=Market.UNITED_STATES,
                    asset_class=AssetClass.EQUITY,
                    symbol="SYNMSFT",
                    trading_symbol="SYNMSFT",
                    name="Synthetic Microsoft",
                    currency="USD",
                ),
            ],
            has_more=False,
        )

    async def get_instrument_metadata(
        self, request: InstrumentMetadataRequest
    ) -> DiscoveredInstrumentRecord | None:
        return None


@pytest.fixture
async def api_client() -> TestClient:
    """Yield a TestClient backed by PostgreSQL with post-test cleanup."""
    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
        ENABLE_PAPER_TRADING=True,
        ENABLE_LIVE_TRADING=False,
    )
    app = create_app(settings=settings)
    registry = ProviderRegistry()
    registry.register(ApiSyntheticProvider())
    app.state.provider_registry = registry

    with TestClient(app) as client:
        yield client

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await session.execute(delete(ProviderInstrumentMapping))
        await session.execute(delete(InstrumentDiscoveryRun))
        await session.execute(delete(Instrument))
        await session.execute(delete(Exchange))
        await session.commit()
    await engine.dispose()


def test_exchanges_markets_and_providers_endpoints(api_client: TestClient) -> None:
    """Metadata endpoints return supported exchanges, markets, and registered providers."""
    ex_resp = api_client.get("/api/v1/instruments/exchanges?market=INDIA")
    assert ex_resp.status_code == 200
    assert any(item["exchange_code"] == "NSE" for item in ex_resp.json())

    mkt_resp = api_client.get("/api/v1/instruments/markets")
    assert mkt_resp.status_code == 200
    assert {m["market"] for m in mkt_resp.json()} == {"INDIA", "UNITED_STATES", "CRYPTO"}

    prov_resp = api_client.get("/api/v1/instruments/providers")
    assert prov_resp.status_code == 200
    providers = prov_resp.json()
    assert len(providers) == 1
    assert providers[0]["provider_code"] == "api_synth"


def test_discovery_run_and_instrument_query_endpoints(api_client: TestClient) -> None:
    """POST discovery-runs, list/filter/search/paginate instruments, and handle 404/400."""
    # Unregistered provider returns 404
    bad_prov = api_client.post(
        "/api/v1/instruments/discovery-runs",
        json={"provider_code": "unknown_feed", "exchange_code": "NASDAQ"},
    )
    assert bad_prov.status_code == 404

    # Incompatible exchange returns 400
    bad_ex = api_client.post(
        "/api/v1/instruments/discovery-runs",
        json={"provider_code": "api_synth", "exchange_code": "NSE"},
    )
    assert bad_ex.status_code == 400

    # Valid discovery run
    run_resp = api_client.post(
        "/api/v1/instruments/discovery-runs",
        json={"provider_code": "api_synth", "exchange_code": "NASDAQ"},
    )
    assert run_resp.status_code == 201
    run_data = run_resp.json()
    assert run_data["status"] == "COMPLETED"
    assert run_data["instruments_created"] == 2

    # List & get discovery runs
    runs_list = api_client.get("/api/v1/instruments/discovery-runs?page=1&page_size=10")
    assert runs_list.status_code == 200
    assert runs_list.json()["total"] == 1

    run_detail = api_client.get(f"/api/v1/instruments/discovery-runs/{run_data['id']}")
    assert run_detail.status_code == 200
    assert run_detail.json()["id"] == run_data["id"]

    # Pagination, filtering, search, and detail
    list_resp = api_client.get(
        "/api/v1/instruments?market=UNITED_STATES&exchange=NASDAQ&asset_class=EQUITY&status=ACTIVE&currency=USD&page=1&page_size=1"
    )
    assert list_resp.status_code == 200
    list_data = list_resp.json()
    assert list_data["total"] == 2
    assert len(list_data["items"]) == 1

    search_resp = api_client.get("/api/v1/instruments?search=Microsoft")
    assert search_resp.status_code == 200
    assert search_resp.json()["total"] == 1
    inst_id = search_resp.json()["items"][0]["id"]

    detail_resp = api_client.get(f"/api/v1/instruments/{inst_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["exchange"]["exchange_code"] == "NASDAQ"

    missing_resp = api_client.get("/api/v1/instruments/999999")
    assert missing_resp.status_code == 404

