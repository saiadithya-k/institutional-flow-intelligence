"""Comprehensive tests for M2.2.7 Upstox Personal Research Market Data Integration."""

from datetime import date, datetime, timezone
from decimal import Decimal
import os
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent_framework.events import EventType
from app.core.config import Settings
from app.entitlements.enums import (
    AuthorizationStatus,
    DataAccessScope,
    DataClassification,
    DataPurpose,
)
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.entitlements.registry import (
    ProviderEntitlementRegistry,
    seed_default_entitlements,
)
from app.main import create_app
from app.market_data.domain.enums import AssetClass, Market
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.personal.models import (
    PersonalDepthSnapshot,
    PersonalIngestionRun,
    PersonalMarketCandle,
    PersonalMarketQuote,
)
from app.market_data.personal.research import (
    compute_bid_ask_imbalance,
    compute_intraday_momentum,
    validate_personal_paper_trading_access,
)
from app.market_data.providers.contracts import (
    InstrumentDiscoveryRequest,
    InstrumentMetadataRequest,
)
from app.market_data.providers.upstox.client import UpstoxClient, UpstoxClientError
from app.market_data.providers.upstox.ingestion import (
    UpstoxPersonalEventPublisher,
    UpstoxPersonalIngestionService,
)
from app.market_data.providers.upstox.protobuf_decoder import (
    decode_feed_response,
    encode_test_feed_response,
)
from app.market_data.providers.upstox.provider import UpstoxProvider
from app.market_data.providers.upstox.schemas import UpstoxCandle, UpstoxDepthLevel
from app.market_data.providers.upstox.validators import (
    normalize_upstox_timestamp,
    redact_upstox_secrets,
    validate_upstox_candle,
)
from app.market_data.providers.upstox.websocket import UpstoxWebSocketManager

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)


def _approved_personal_policy() -> DataAccessPolicyService:
    registry = seed_default_entitlements(ProviderEntitlementRegistry())
    registry.update_status(
        "UPSTOX",
        AuthorizationStatus.APPROVED,
        actor="owner_local",
        reason="Local personal Analytics Token verified.",
    )
    return DataAccessPolicyService(registry)


def test_upstox_disabled_by_default_and_secret_redaction() -> None:
    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
    )
    assert settings.UPSTOX_ENABLED is False
    assert settings.UPSTOX_CONNECTION_ENABLED is False
    assert settings.UPSTOX_ACCESS_MODE == "personal"
    assert settings.UPSTOX_ANALYTICS_TOKEN is None

    fake_token = "synthetic_upstox_token_123456"
    scrubbed = redact_upstox_secrets(
        f"Authorization: Bearer {fake_token} failed with {fake_token}",
        token=fake_token,
    )
    assert fake_token not in scrubbed
    assert "REDACTED" in scrubbed


@pytest.mark.asyncio
async def test_upstox_missing_invalid_token_and_rate_limit_handling() -> None:
    missing_client = UpstoxClient(analytics_token=None)
    missing_res = await missing_client.validate_analytics_token()
    assert missing_res.valid is False
    assert missing_res.error_code == "upstox_token_missing"

    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if request.url.path in ("/v2/user/profile", "/v3/feed/market-data-feed/authorize"):
            return httpx.Response(401, json={"status": "error"})
        if request.url.path.startswith("/v3/historical-candle"):
            return httpx.Response(429, headers={"Retry-After": "0.01"})
        return httpx.Response(404)

    http = httpx.AsyncClient(base_url="https://api.upstox.com", transport=httpx.MockTransport(handler))
    client = UpstoxClient(analytics_token="invalid_tok", max_retries=1, http_client=http)
    invalid_res = await client.validate_analytics_token()
    assert invalid_res.valid is False
    assert invalid_res.error_code == "upstox_invalid_or_expired_token"

    with pytest.raises(UpstoxClientError) as exc_info:
        await client.get_historical_candles_v3(
            instrument_key="NSE_EQ|INE002A01018",
            unit="days",
            interval=1,
            to_date=date(2026, 12, 10),
        )
    assert exc_info.value.status_code == 429
    assert call_count >= 2
    await http.aclose()


def test_upstox_personal_entitlement_and_scope_rejections() -> None:
    policy = _approved_personal_policy()
    assert policy.check_access("UPSTOX", DataPurpose.INGESTION, DataAccessScope.PERSONAL).allowed is True
    assert policy.check_access("UPSTOX", DataPurpose.STORAGE, DataAccessScope.PERSONAL).allowed is True
    assert policy.check_access("UPSTOX", DataPurpose.BACKTESTING, DataAccessScope.PERSONAL).allowed is True
    assert policy.check_access("UPSTOX", DataPurpose.ML_TRAINING, DataAccessScope.PERSONAL).allowed is True
    assert policy.check_access("UPSTOX", DataPurpose.PAPER_TRADING, DataAccessScope.PERSONAL).allowed is True

    for forbidden_scope in (
        DataAccessScope.TEAM,
        DataAccessScope.ORGANIZATION,
        DataAccessScope.PUBLIC,
    ):
        dec = policy.check_access("UPSTOX", DataPurpose.ANALYTICS, forbidden_scope)
        assert dec.allowed is False


@pytest.mark.asyncio
async def test_upstox_redis_isolation_blocks_shared_streams() -> None:
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")
    pub = UpstoxPersonalEventPublisher(mock_redis, policy_service=_approved_personal_policy())

    with pytest.raises(ValueError):
        await pub.publish(
            event_type=EventType.MARKET_DATA_VALIDATED,
            correlation_id="c1",
            payload={},
        )

    entry_id = await pub.publish(
        event_type=EventType.PERSONAL_UPSTOX_FEED_RECEIVED,
        correlation_id="c2",
        payload={"instrument_key": "NSE_EQ|INE002A01018"},
    )
    assert entry_id == "1-0"
    stream_arg = mock_redis.xadd.call_args.args[0]
    assert stream_arg.startswith("ifi:personal:upstox.")


@pytest.mark.asyncio
async def test_historical_intraday_candles_timestamps_and_quality_validation() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "/v3/historical-candle/intraday/" in request.url.path:
            return httpx.Response(
                200,
                json={"status": "success", "data": {"candles": [["2026-12-10T09:15:00+05:30", 100.0, 105.0, 99.0, 103.5, 5000, 0]]}},
            )
        return httpx.Response(
            200,
            json={"status": "success", "data": {"candles": [["2026-12-09T00:00:00+05:30", 95.0, 101.0, 94.0, 100.0, 12000, 100]]}},
        )

    http = httpx.AsyncClient(base_url="https://api.upstox.com", transport=httpx.MockTransport(handler))
    client = UpstoxClient(analytics_token="tok_valid", http_client=http)
    hist = await client.get_historical_candles_v3(
        instrument_key="NSE_EQ|INE002A01018",
        unit="days",
        interval=1,
        to_date=date(2026, 12, 10),
        from_date=date(2026, 12, 1),
    )
    assert len(hist) == 1
    assert hist[0].open_time_utc.tzinfo == timezone.utc
    assert "+05:30" in hist[0].exchange_timestamp_ist

    intra = await client.get_intraday_candles_v3(
        instrument_key="NSE_EQ|INE002A01018",
        unit="minutes",
        interval=5,
    )
    assert len(intra) == 1
    assert intra[0].interval == "5m"
    assert intra[0].open_time_utc == datetime(2026, 12, 10, 3, 45, tzinfo=timezone.utc)

    # Data quality failure: high < low
    bad = UpstoxCandle(
        instrument_key="NSE_EQ|INE002A01018",
        interval="1d",
        open_time_utc=datetime(2026, 12, 10, tzinfo=timezone.utc),
        exchange_timestamp_ist="2026-12-10T05:30:00+05:30",
        open=Decimal("100"),
        high=Decimal("90"),
        low=Decimal("95"),
        close=Decimal("98"),
        volume=10,
    )
    with pytest.raises(ValueError):
        validate_upstox_candle(bad)
    await http.aclose()


@pytest.mark.asyncio
async def test_protobuf_decoding_full_d30_dedup_and_subscription_limits() -> None:
    depth_30 = [(10 + i, 100.0 - i * 0.05, 12 + i, 100.5 + i * 0.05) for i in range(30)]
    payload = encode_test_feed_response(
        instrument_key="NSE_EQ|INE002A01018",
        ltp=100.25,
        ltt_ms=1765338300000,
        ltq=25,
        cp=99.5,
        current_ts_ms=1765338300500,
        depth_levels=depth_30,
        request_mode=3,
    )
    decoded = decode_feed_response(payload)
    assert len(decoded.ticks) == 1
    tick = decoded.ticks[0]
    assert tick.feed_mode == "full_d30"
    assert len(tick.depth) == 30
    assert tick.ltp == Decimal("100.25")
    assert tick.data_classification == DataClassification.PERSONAL_RESTRICTED

    ws = UpstoxWebSocketManager(client=UpstoxClient(analytics_token="tok"))
    first = await ws.handle_binary_frame(payload)
    second = await ws.handle_binary_frame(payload)
    assert first is not None
    assert second is None
    assert ws.duplicates_dropped == 1

    # Subscription budget limits
    with pytest.raises(ValueError):
        ws.subscribe([f"NSE_EQ|KEY{i}" for i in range(5001)], mode="ltpc")
    with pytest.raises(ValueError):
        ws.subscribe([f"NSE_EQ|KEY{i}" for i in range(51)], mode="full_d30")


def test_instrument_key_mapping_research_lineage_and_paper_trading() -> None:
    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
    )
    provider = UpstoxProvider(settings=settings)
    rec = provider.build_instrument_record(
        exchange_code="NSE",
        symbol="RELIANCE",
        isin="INE002A01018",
        instrument_key="NSE_EQ|INE002A01018",
        name="Reliance Industries Limited",
    )
    provider.register_instrument_records([rec])
    assert provider.capabilities().supported_markets == [Market.INDIA]
    assert provider.capabilities().supported_exchanges == ["NSE", "BSE"]

    policy = _approved_personal_policy()
    imb = compute_bid_ask_imbalance(
        [UpstoxDepthLevel(bid_price=Decimal("100"), bid_quantity=200, ask_price=Decimal("101"), ask_quantity=100)],
        policy_service=policy,
    )
    assert imb["lineage"]["source_providers"] == ["UPSTOX"]
    with pytest.raises(DataAccessDeniedError):
        compute_bid_ask_imbalance([], policy_service=policy, requested_scope=DataAccessScope.TEAM)

    mom = compute_intraday_momentum(
        [
            UpstoxCandle(
                instrument_key="NSE_EQ|INE002A01018",
                interval="5m",
                open_time_utc=datetime(2026, 12, 10, 4, 0, tzinfo=timezone.utc),
                exchange_timestamp_ist="2026-12-10T09:30:00+05:30",
                open=Decimal("100"),
                high=Decimal("102"),
                low=Decimal("99"),
                close=Decimal("102"),
                volume=500,
            )
        ],
        policy_service=policy,
    )
    assert mom["return_pct"] == 2.0

    # Paper trading allowed only in PERSONAL scope, live trading always disabled
    assert validate_personal_paper_trading_access(settings=settings, policy_service=policy).allowed is True
    assert settings.ENABLE_LIVE_TRADING is False


@pytest.mark.asyncio
async def test_upstox_personal_db_isolation_and_owner_api_endpoints() -> None:
    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        ex = (await session.execute(select(Exchange).where(Exchange.exchange_code == "NSE"))).scalar_one_or_none()
        if ex is None:
            ex = Exchange(
                exchange_code="NSE",
                exchange_name="National Stock Exchange of India",
                market=Market.INDIA.value,
                country="IN",
                timezone="Asia/Kolkata",
                currency="INR",
                is_active=True,
            )
            session.add(ex)
            await session.flush()
        inst = (
            await session.execute(
                select(Instrument).where(Instrument.exchange_id == ex.id, Instrument.symbol == "RELIANCE")
            )
        ).scalar_one_or_none()
        if inst is None:
            inst = Instrument(
                exchange_id=ex.id,
                market=Market.INDIA.value,
                asset_class=AssetClass.EQUITY.value,
                symbol="RELIANCE",
                trading_symbol="RELIANCE",
                name="Reliance Industries Limited",
                isin="INE002A01018",
                exchange_instrument_id="NSE_EQ|INE002A01018",
                currency="INR",
            )
            session.add(inst)
        await session.commit()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={"status": "success", "data": {"candles": [["2026-12-10T09:15:00+05:30", 100.0, 105.0, 99.0, 103.5, 5000, 0]]}},
            )

        http = httpx.AsyncClient(base_url="https://api.upstox.com", transport=httpx.MockTransport(handler))
        settings = Settings(
            _env_file=None,
            APP_ENV="testing",
            DATABASE_URL=TEST_PG_URL,
            REDIS_URL="redis://localhost:6379/0",
            UPSTOX_ENABLED=True,
            UPSTOX_ANALYTICS_TOKEN="tok_test_synthetic",
        )
        provider = UpstoxProvider(settings=settings, client=UpstoxClient(analytics_token="tok_test_synthetic", http_client=http))
        svc = UpstoxPersonalIngestionService(
            session=session,
            provider=provider,
            settings=settings,
            policy_service=_approved_personal_policy(),
        )
        run = await svc.sync_historical_candles_v3(
            instrument_key="NSE_EQ|INE002A01018",
            unit="days",
            interval=1,
            to_date=date(2026, 12, 10),
        )
        assert run.records_inserted == 1
        personal_count = int((await session.execute(select(func.count()).select_from(PersonalMarketCandle))).scalar_one())
        assert personal_count == 1
        await http.aclose()

        from app.market_data.quality.models import (
            PersonalMarketDataQuality,
            PersonalMarketDataRejection,
        )

        await session.execute(delete(PersonalMarketDataRejection))
        await session.execute(delete(PersonalMarketDataQuality))
        await session.execute(delete(PersonalDepthSnapshot))
        await session.execute(delete(PersonalMarketQuote))
        await session.execute(delete(PersonalMarketCandle))
        await session.execute(delete(PersonalIngestionRun))
        await session.execute(delete(Instrument))
        await session.execute(delete(Exchange))
        await session.commit()
    await engine.dispose()

    app = create_app(
        settings=Settings(
            _env_file=None,
            APP_ENV="testing",
            DATABASE_URL=TEST_PG_URL,
            REDIS_URL="redis://localhost:6379/0",
        )
    )
    with TestClient(app) as client:
        st = client.get("/api/v1/upstox/status")
        assert st.status_code == 200
        assert st.json()["enabled"] is False
        assert "UPSTOX_ANALYTICS_TOKEN" not in st.text

        cap = client.get("/api/v1/upstox/capabilities")
        assert cap.status_code == 200
        assert "NSE" in cap.json()["supported_exchanges"]

        conn = client.post("/api/v1/upstox/connect")
        assert conn.status_code == 403
