"""Tests for Binance Redis event publication and /api/v1/market-data API endpoints."""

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
from app.market_data.instruments.models import (
    Exchange,
    Instrument,
    InstrumentDiscoveryRun,
    ProviderInstrumentMapping,
)
from app.market_data.providers.binance.client import BinanceRestClient
from app.market_data.providers.binance.events import BinanceEventPublisher
from app.market_data.providers.binance.provider import BinanceSpotProvider
from app.market_data.timeseries.models import MarketCandle, MarketTrade
from tests.conftest import make_test_policy_service

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)


async def test_redis_event_publisher_success_and_unavailable_behavior() -> None:
    """BinanceEventPublisher publishes via XADD and handles Redis failures safely."""
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1733800000000-0")
    publisher = BinanceEventPublisher(
        mock_redis,
        max_retries=1,
        policy_service=make_test_policy_service(["BINANCE"]),
    )

    evt = publisher.build_market_event(
        event_type=EventType.MARKET_DATA_VALIDATED,
        exchange_code="BINANCE",
        instrument_id=1,
        exchange_timestamp=None,
        idempotency_key="k1",
        payload={"symbol": "BTCUSDT"},
    )
    entry_id = await publisher.publish_event(evt)
    assert entry_id == "1733800000000-0"
    assert publisher.published_count == 1
    assert publisher.failed_count == 0

    # Simulate Redis outage
    failing_redis = AsyncMock()
    failing_redis.xadd = AsyncMock(side_effect=ConnectionError("Redis down"))
    fail_pub = BinanceEventPublisher(
        failing_redis,
        max_retries=1,
        policy_service=make_test_policy_service(["BINANCE"]),
    )
    fail_pub.backoff.config.initial_delay_seconds = 0.01

    dropped_id = await fail_pub.publish_event(evt)
    assert dropped_id is None
    assert fail_pub.failed_count == 1
    assert "Redis down" in (fail_pub.last_error or "")


@pytest.fixture
async def binance_api_client() -> TestClient:
    """Yield a TestClient with mocked Binance HTTP transport and PostgreSQL cleanup."""
    exchange_payload = {
        "timezone": "UTC",
        "serverTime": 1733800000000,
        "rateLimits": [{"rateLimitType": "REQUEST_WEIGHT", "limit": 6000}],
        "symbols": [
            {
                "symbol": "BTCUSDT",
                "status": "TRADING",
                "baseAsset": "BTC",
                "quoteAsset": "USDT",
                "isSpotTradingAllowed": True,
                "permissions": ["SPOT"],
                "filters": [
                    {"filterType": "PRICE_FILTER", "tickSize": "0.01"},
                    {"filterType": "LOT_SIZE", "minQty": "0.00001", "stepSize": "0.00001"},
                ],
            }
        ],
    }
    klines_payload = [
        [1733800000000, "100.0", "105.0", "98.0", "102.0", "10.0", 1733803599999, "1020.0", 10, "5.0", "510.0", "0"],
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/api/v3/ping":
            return httpx.Response(200, json={})
        if p == "/api/v3/time":
            return httpx.Response(200, json={"serverTime": 1733800000000})
        if p == "/api/v3/exchangeInfo":
            return httpx.Response(200, json=exchange_payload)
        if p == "/api/v3/klines":
            return httpx.Response(200, json=klines_payload)
        if p == "/api/v3/ticker/bookTicker":
            return httpx.Response(
                200,
                json={"symbol": "BTCUSDT", "bidPrice": "101.9", "bidQty": "1.0", "askPrice": "102.1", "askQty": "1.5"},
            )
        return httpx.Response(404, json={})

    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
        BINANCE_ENABLED=True,
        BINANCE_INITIAL_SYMBOLS=["BTCUSDT"],
        BINANCE_INITIAL_TIMEFRAMES=["1h"],
    )
    app = create_app(settings=settings)
    mock_http = httpx.AsyncClient(
        base_url="https://data-api.binance.vision",
        transport=httpx.MockTransport(handler),
    )

    with TestClient(app) as client:
        app.state.binance_provider = BinanceSpotProvider(
            settings=settings, rest_client=BinanceRestClient(http_client=mock_http)
        )
        app.state.provider_registry.unregister("binance_spot")
        app.state.provider_registry.register(app.state.binance_provider)
        app.state.data_access_policy_service = make_test_policy_service(["BINANCE"])
        yield client

    await mock_http.aclose()

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await session.execute(delete(MarketCandle))
        await session.execute(delete(MarketTrade))
        await session.execute(delete(ProviderInstrumentMapping))
        await session.execute(delete(InstrumentDiscoveryRun))
        await session.execute(delete(Instrument))
        await session.execute(delete(Exchange))
        await session.commit()
    await engine.dispose()


def test_binance_api_endpoints_end_to_end(binance_api_client: TestClient) -> None:
    """Verify health, symbols, discovery, historical sync, candles, order-book, and status."""
    health = binance_api_client.get("/api/v1/market-data/providers/binance/health")
    assert health.status_code == 200
    assert health.json()["healthy"] is True

    syms = binance_api_client.get("/api/v1/market-data/providers/binance/symbols")
    assert syms.status_code == 200
    assert syms.json()[0]["symbol"] == "BTCUSDT"

    disc = binance_api_client.post(
        "/api/v1/market-data/providers/binance/discovery",
        json={"filter_mode": "allowlist", "symbols": ["BTCUSDT"]},
    )
    assert disc.status_code == 200
    assert disc.json()["instruments_created"] == 1

    sync = binance_api_client.post(
        "/api/v1/market-data/providers/binance/historical-sync",
        json={"symbols": ["BTCUSDT"], "timeframes": ["1h"], "days": 1},
    )
    assert sync.status_code == 200
    assert sync.json()["candles_inserted"] == 1

    candles = binance_api_client.get("/api/v1/market-data/candles?symbol=BTCUSDT&timeframe=1h")
    assert candles.status_code == 200
    assert candles.json()["total"] == 1

    bad_tf = binance_api_client.get("/api/v1/market-data/candles?symbol=BTCUSDT&timeframe=99m")
    assert bad_tf.status_code == 400

    ob = binance_api_client.get("/api/v1/market-data/order-book?symbol=BTCUSDT")
    assert ob.status_code == 200
    assert ob.json()["book_ticker"]["symbol"] == "BTCUSDT"

    status = binance_api_client.get("/api/v1/market-data/ingestion/status")
    assert status.status_code == 200
    assert status.json()["stored_candles_total"] == 1

