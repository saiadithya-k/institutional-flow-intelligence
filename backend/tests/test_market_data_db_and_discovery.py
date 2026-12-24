"""Database and Discovery Service tests for M2.1 against PostgreSQL."""

from datetime import datetime, timezone
from decimal import Decimal
import os

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.market_data.domain.enums import (
    AssetClass,
    DiscoveryRunStatus,
    InstrumentStatus,
    Market,
)
from app.market_data.exchanges.registry import ExchangeRegistry
from app.market_data.instruments.discovery import InstrumentDiscoveryService
from app.market_data.instruments.models import (
    Exchange,
    Instrument,
    InstrumentDiscoveryRun,
    ProviderInstrumentMapping,
)
from app.market_data.instruments.repository import InstrumentRepository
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


class ScriptedSyntheticProvider(MarketDataProvider):
    """Synthetic provider returning scripted pages for discovery tests."""

    def __init__(self, code: str, pages: list[InstrumentDiscoveryPage]) -> None:
        self._code = code
        self._pages = pages
        self._call_index = 0

    @property
    def provider_code(self) -> str:
        return self._code

    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_code=self._code,
            provider_name="Scripted Synthetic Provider",
            supported_markets=[Market.INDIA, Market.UNITED_STATES, Market.CRYPTO],
            supported_exchanges=["NSE", "NASDAQ", "BINANCE"],
        )

    async def health_check(self) -> ProviderHealthInfo:
        return ProviderHealthInfo(provider_code=self._code, healthy=True)

    async def discover_instruments(
        self, request: InstrumentDiscoveryRequest
    ) -> InstrumentDiscoveryPage:
        if self._call_index >= len(self._pages):
            return InstrumentDiscoveryPage(records=[], has_more=False)
        page = self._pages[self._call_index]
        self._call_index += 1
        return page

    async def get_instrument_metadata(
        self, request: InstrumentMetadataRequest
    ) -> DiscoveredInstrumentRecord | None:
        return None


@pytest.fixture
async def pg_session() -> AsyncSession:
    """Provide an async PostgreSQL session and clean up synthetic rows afterwards."""
    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        try:
            yield session
        finally:
            await session.rollback()
            await session.execute(delete(ProviderInstrumentMapping))
            await session.execute(delete(InstrumentDiscoveryRun))
            await session.execute(delete(Instrument))
            await session.execute(delete(Exchange))
            await session.commit()
    await engine.dispose()


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
        ENABLE_PAPER_TRADING=True,
        ENABLE_LIVE_TRADING=False,
    )


async def test_db_instrument_constraints_and_nullable_identifiers(
    pg_session: AsyncSession,
) -> None:
    """Verify exchange relations, nullable ISINs/ext IDs, duplicate protection, and rollback."""
    repo = InstrumentRepository(pg_session)
    ex_meta = ExchangeRegistry().require("NASDAQ")
    exchange = await repo.get_or_create_exchange(ex_meta)

    now = datetime.now(timezone.utc)
    inst1 = Instrument(
        exchange_id=exchange.id,
        market="UNITED_STATES",
        asset_class="EQUITY",
        symbol="SYNTH1",
        trading_symbol="SYNTH1",
        name="Synthetic One",
        isin=None,
        exchange_instrument_id=None,
        currency="USD",
        status="ACTIVE",
        metadata_json={},
        first_seen_at=now,
        last_seen_at=now,
    )
    inst2 = Instrument(
        exchange_id=exchange.id,
        market="UNITED_STATES",
        asset_class="EQUITY",
        symbol="SYNTH2",
        trading_symbol="SYNTH2",
        name="Synthetic Two",
        isin=None,
        exchange_instrument_id=None,
        currency="USD",
        status="ACTIVE",
        metadata_json={},
        first_seen_at=now,
        last_seen_at=now,
    )
    pg_session.add_all([inst1, inst2])
    await pg_session.commit()
    inst1_id = inst1.id
    inst2_id = inst2.id

    fetched = await repo.get_instrument_by_id(inst1_id)
    assert fetched is not None
    assert fetched.exchange.exchange_code == "NASDAQ"

    # Duplicate (exchange_id, symbol, asset_class) must fail
    dup = Instrument(
        exchange_id=exchange.id,
        market="UNITED_STATES",
        asset_class="EQUITY",
        symbol="SYNTH1",
        trading_symbol="SYNTH1",
        currency="USD",
        status="ACTIVE",
        metadata_json={},
        first_seen_at=now,
        last_seen_at=now,
    )
    pg_session.add(dup)
    with pytest.raises(IntegrityError):
        await pg_session.flush()
    await pg_session.rollback()

    # Duplicate active provider mapping must fail
    m1 = ProviderInstrumentMapping(
        instrument_id=inst1_id,
        provider_code="prov_a",
        provider_instrument_id="ext_1",
        provider_symbol="SYNTH1",
        provider_metadata={},
        is_active=True,
    )
    m2 = ProviderInstrumentMapping(
        instrument_id=inst2_id,
        provider_code="prov_a",
        provider_instrument_id="ext_1",
        provider_symbol="SYNTH2",
        provider_metadata={},
        is_active=True,
    )
    pg_session.add(m1)
    await pg_session.flush()
    pg_session.add(m2)
    with pytest.raises(IntegrityError):
        await pg_session.flush()
    await pg_session.rollback()


async def test_discovery_idempotency_updates_and_preservation_rules(
    pg_session: AsyncSession,
) -> None:
    """Discovery creates, updates idempotently, preserves reliable fields, and never auto-delists."""
    settings = _make_settings()
    reg = ProviderRegistry()

    initial_record = DiscoveredInstrumentRecord(
        provider_instrument_id="syn-nse-1",
        provider_symbol="SYNINFY-EQ",
        exchange_code="NSE",
        market=Market.INDIA,
        asset_class=AssetClass.EQUITY,
        symbol="syninfy",
        trading_symbol="SYNINFY-EQ",
        name="Synthetic Infosys",
        isin="INE009A01021",
        exchange_instrument_id="NSE_1594",
        currency="INR",
        lot_size=Decimal("1"),
        status=InstrumentStatus.ACTIVE,
        provider_timestamp=datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc),
    )
    second_record = DiscoveredInstrumentRecord(
        provider_instrument_id="syn-nse-2",
        provider_symbol="SYNTCS-EQ",
        exchange_code="NSE",
        market=Market.INDIA,
        asset_class=AssetClass.EQUITY,
        symbol="SYNTCS",
        trading_symbol="SYNTCS-EQ",
        name="Synthetic TCS",
        currency="INR",
        status=InstrumentStatus.ACTIVE,
    )

    reg.register(
        ScriptedSyntheticProvider(
            "syn_prov",
            [InstrumentDiscoveryPage(records=[initial_record, second_record], has_more=False)],
        )
    )

    service = InstrumentDiscoveryService(
        session=pg_session, settings=settings, provider_registry=reg
    )
    run1 = await service.run_discovery(provider_code="syn_prov", exchange_code="NSE")
    assert run1.status == DiscoveryRunStatus.COMPLETED.value
    assert run1.instruments_discovered == 2
    assert run1.instruments_created == 2
    assert run1.instruments_updated == 0
    assert run1.instruments_rejected == 0

    # Second run: missing ISIN/name on initial_record must NOT overwrite reliable values,
    # and omitting second_record must NOT mark it DELISTED.
    reg.unregister("syn_prov")
    updated_record = DiscoveredInstrumentRecord(
        provider_instrument_id="syn-nse-1",
        provider_symbol="SYNINFY-EQ",
        exchange_code="NSE",
        market=Market.INDIA,
        asset_class=AssetClass.EQUITY,
        symbol="SYNINFY",
        trading_symbol="SYNINFY-EQ",
        name=None,
        isin=None,
        exchange_instrument_id=None,
        currency="INR",
        status=InstrumentStatus.UNKNOWN,
    )
    reg.register(
        ScriptedSyntheticProvider(
            "syn_prov",
            [InstrumentDiscoveryPage(records=[updated_record], has_more=False)],
        )
    )

    run2 = await service.run_discovery(provider_code="syn_prov", exchange_code="NSE")
    assert run2.status == DiscoveryRunStatus.COMPLETED.value
    assert run2.instruments_created == 0
    assert run2.instruments_updated == 1

    repo = InstrumentRepository(pg_session)
    items, total = await repo.list_instruments(exchange_code="NSE")
    assert total == 2
    by_symbol = {item.symbol: item for item in items}
    assert by_symbol["SYNINFY"].isin == "INE009A01021"
    assert by_symbol["SYNINFY"].name == "Synthetic Infosys"
    assert by_symbol["SYNINFY"].exchange_instrument_id == "NSE_1594"
    assert by_symbol["SYNINFY"].status == "ACTIVE"
    assert by_symbol["SYNTCS"].status == "ACTIVE"


async def test_discovery_handles_duplicates_and_partial_failures(
    pg_session: AsyncSession,
) -> None:
    """Duplicate batch records and invalid records are rejected without corrupting valid rows."""
    settings = _make_settings()
    reg = ProviderRegistry()

    valid_crypto = DiscoveredInstrumentRecord(
        provider_instrument_id="bin-btc-usdt",
        provider_symbol="BTCUSDT",
        exchange_code="BINANCE",
        market=Market.CRYPTO,
        asset_class=AssetClass.CRYPTO_SPOT,
        symbol="btcusdt",
        trading_symbol="BTC/USDT",
        base_asset="BTC",
        quote_asset="USDT",
        currency="USDT",
    )
    # Missing base_asset/quote_asset for CRYPTO_SPOT -> rejected by ExchangeAwareIdentifier
    invalid_crypto = DiscoveredInstrumentRecord(
        provider_instrument_id="bin-bad",
        provider_symbol="BADPAIR",
        exchange_code="BINANCE",
        market=Market.CRYPTO,
        asset_class=AssetClass.CRYPTO_SPOT,
        symbol="BADPAIR",
        trading_symbol="BAD/PAIR",
        currency="USDT",
    )

    reg.register(
        ScriptedSyntheticProvider(
            "crypto_prov",
            [
                InstrumentDiscoveryPage(
                    records=[valid_crypto, valid_crypto, invalid_crypto],
                    has_more=False,
                )
            ],
        )
    )

    service = InstrumentDiscoveryService(
        session=pg_session, settings=settings, provider_registry=reg
    )
    run = await service.run_discovery(provider_code="crypto_prov", exchange_code="BINANCE")

    assert run.status == DiscoveryRunStatus.PARTIAL_FAILURE.value
    assert run.instruments_discovered == 3
    assert run.instruments_created == 1
    assert run.instruments_rejected == 2
    assert run.error_summary is not None
