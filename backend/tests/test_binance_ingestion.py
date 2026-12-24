"""Tests for Binance validators and TimescaleDB historical candle/trade ingestion."""

from datetime import datetime, timezone
from decimal import Decimal
import os

import httpx
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.market_data.exchanges.registry import ExchangeRegistry
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.instruments.repository import InstrumentRepository
from app.market_data.providers.binance.client import BinanceRestClient
from app.market_data.providers.binance.ingestion import BinanceIngestionService
from app.market_data.providers.binance.provider import BinanceSpotProvider
from app.market_data.providers.binance.validators import (
    DataValidationError,
    parse_and_validate_agg_trade,
    parse_and_validate_kline,
    parse_and_validate_raw_trade,
)
from app.market_data.timeseries.models import MarketCandle, MarketTrade
from tests.conftest import make_test_policy_service

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)


def test_kline_and_trade_validators_reject_invalid_payloads() -> None:
    """OHLCV inconsistencies, negative quantities, and missing fields raise DataValidationError."""
    valid_kline = [
        1733800000000,
        "100.0",
        "105.0",
        "98.0",
        "102.0",
        "10.5",
        1733803599999,
        "1060.0",
        42,
        "5.0",
        "505.0",
        "0",
    ]
    parsed = parse_and_validate_kline(valid_kline, symbol="BTCUSDT", timeframe="1h")
    assert parsed.open == Decimal("100.0")
    assert parsed.open_time.tzinfo == timezone.utc

    # High < Low must fail
    bad_kline = list(valid_kline)
    bad_kline[2] = "95.0"
    with pytest.raises(DataValidationError):
        parse_and_validate_kline(bad_kline, symbol="BTCUSDT", timeframe="1h")

    # Negative volume must fail
    bad_vol = list(valid_kline)
    bad_vol[5] = "-1.0"
    with pytest.raises(DataValidationError):
        parse_and_validate_kline(bad_vol, symbol="BTCUSDT", timeframe="1h")

    # Raw vs Aggregate trade parsing and buyer-maker flag
    raw_t = parse_and_validate_raw_trade(
        {
            "id": 101,
            "price": "50000.00",
            "qty": "0.5",
            "quoteQty": "25000.00",
            "time": 1733800000000,
            "isBuyerMaker": True,
        },
        symbol="BTCUSDT",
    )
    assert raw_t.trade_kind == "RAW"
    assert raw_t.is_buyer_maker is True

    agg_t = parse_and_validate_agg_trade(
        {"a": 202, "p": "50001.00", "q": "0.25", "T": 1733800001000, "m": False},
        symbol="BTCUSDT",
    )
    assert agg_t.trade_kind == "AGGREGATE"
    assert agg_t.is_buyer_maker is False

    with pytest.raises(DataValidationError):
        parse_and_validate_raw_trade(
            {"id": 1, "price": "-10", "qty": "1", "time": 1733800000000, "isBuyerMaker": False},
            symbol="BTCUSDT",
        )


@pytest.fixture
async def ts_session() -> AsyncSession:
    """Provide async session with BINANCE BTCUSDT instrument and post-test cleanup."""
    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        repo = InstrumentRepository(session)
        ex = await repo.get_or_create_exchange(ExchangeRegistry().require("BINANCE"))
        now = datetime.now(timezone.utc)
        inst = Instrument(
            exchange_id=ex.id,
            market="CRYPTO",
            asset_class="CRYPTO_SPOT",
            symbol="BTCUSDT",
            trading_symbol="BTC/USDT",
            base_asset="BTC",
            quote_asset="USDT",
            currency="USDT",
            status="ACTIVE",
            metadata_json={},
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(inst)
        await session.commit()
        try:
            yield session
        finally:
            await session.rollback()
            await session.execute(delete(MarketCandle))
            await session.execute(delete(MarketTrade))
            await session.execute(delete(Instrument))
            await session.execute(delete(Exchange))
            await session.commit()
    await engine.dispose()


async def test_historical_candle_and_trade_sync_deduplication(
    ts_session: AsyncSession,
) -> None:
    """Historical sync inserts candles/trades and deduplicates repeated runs."""
    kline_rows = [
        [1733800000000, "100.0", "105.0", "98.0", "102.0", "10.0", 1733803599999, "1020.0", 10, "5.0", "510.0", "0"],
        [1733803600000, "102.0", "106.0", "101.0", "104.0", "12.0", 1733807199999, "1248.0", 15, "6.0", "624.0", "0"],
    ]
    agg_rows = [
        {"a": 5001, "p": "104.0", "q": "1.5", "T": 1733803600500, "m": True},
        {"a": 5002, "p": "104.5", "q": "2.0", "T": 1733803601500, "m": False},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v3/klines":
            return httpx.Response(200, json=kline_rows)
        if request.url.path == "/api/v3/aggTrades":
            return httpx.Response(200, json=agg_rows)
        return httpx.Response(404, json={})

    http_client = httpx.AsyncClient(
        base_url="https://data-api.binance.vision",
        transport=httpx.MockTransport(handler),
    )
    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
        BINANCE_ENABLED=True,
        BINANCE_INITIAL_SYMBOLS=["BTCUSDT"],
        BINANCE_INITIAL_TIMEFRAMES=["1h"],
    )
    provider = BinanceSpotProvider(
        settings=settings, rest_client=BinanceRestClient(http_client=http_client)
    )
    ingestion = BinanceIngestionService(
        session=ts_session,
        provider=provider,
        settings=settings,
        policy_service=make_test_policy_service(["BINANCE"]),
    )

    res1 = await ingestion.sync_historical_candles(symbols=["BTCUSDT"], timeframes=["1h"], days=1)
    assert res1["candles_fetched"] == 2
    assert res1["candles_inserted"] == 2

    # Second run must insert 0 duplicates
    res2 = await ingestion.sync_historical_candles(symbols=["BTCUSDT"], timeframes=["1h"], days=1)
    assert res2["candles_inserted"] == 0

    candle_count = (await ts_session.execute(select(func.count()).select_from(MarketCandle))).scalar_one()
    assert candle_count == 2

    tr1 = await ingestion.sync_trades(symbol="BTCUSDT", use_agg_trades=True)
    assert tr1["trades_inserted"] == 2
    tr2 = await ingestion.sync_trades(symbol="BTCUSDT", use_agg_trades=True)
    assert tr2["trades_inserted"] == 0

    await http_client.aclose()



async def test_unfinished_candle_is_corrected_and_finished_one_is_not(ts_session: AsyncSession) -> None:
    """A candle saved before it closed gets its final values on a later run."""
    hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    open_ms = int(hour.timestamp() * 1000)

    class Provider:
        def __init__(self) -> None:
            self.close = "101.0"

        async def fetch_klines(self, **_):
            def row(start: int, close: str) -> list:
                return [start, "100.0", "110.0", "90.0", close, "1.0", start + 3_599_999, "100.0", 1, "1.0", "100.0", "0"]

            return [
                parse_and_validate_kline(row(t, self.close), symbol="BTCUSDT", timeframe="1h")
                for t in (open_ms - 3_600_000, open_ms)
            ]

    provider = Provider()
    service = BinanceIngestionService(
        session=ts_session,
        provider=provider,  # type: ignore[arg-type]
        settings=Settings(APP_ENV="testing", DATABASE_URL=TEST_PG_URL, REDIS_URL="redis://localhost/15"),
        policy_service=make_test_policy_service(["BINANCE"]),
    )

    async def closes() -> list[Decimal]:
        rows = await ts_session.scalars(select(MarketCandle.close).order_by(MarketCandle.open_time))
        return list(rows)

    for close, saved in (("101.0", ["101", "101"]), ("105.0", ["101", "105"])):
        provider.close = close
        res = await service.sync_historical_candles(symbols=["BTCUSDT"], timeframes=["1h"])
        assert res["errors"] == []
        assert await closes() == [Decimal(v) for v in saved]
