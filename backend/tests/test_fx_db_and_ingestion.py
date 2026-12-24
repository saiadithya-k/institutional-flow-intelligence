"""PostgreSQL/TimescaleDB and chunked historical ingestion tests for M2.2.2."""

from datetime import date
from decimal import Decimal
import os

import httpx
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.market_data.domain.enums import DiscoveryRunStatus
from app.market_data.fx.ingestion import FxIngestionService
from app.market_data.fx.models import FxCurrency, FxReferenceRate, FxSyncRun
from app.market_data.fx.repository import FxRepository
from app.market_data.providers.frankfurter.client import FrankfurterClient
from app.market_data.providers.frankfurter.constants import FxSourceMode
from app.market_data.providers.frankfurter.provider import FrankfurterProvider
from tests.conftest import make_test_policy_service
from app.market_data.providers.frankfurter.schemas import FrankfurterRateObservation

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)


@pytest.fixture
async def fx_session() -> AsyncSession:
    """Provide async PostgreSQL session with post-test cleanup."""
    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        try:
            yield session
        finally:
            await session.rollback()
            await session.execute(delete(FxReferenceRate))
            await session.execute(delete(FxSyncRun))
            await session.execute(delete(FxCurrency))
            await session.commit()
    await engine.dispose()


async def test_fx_blended_vs_source_separation_and_revisions(
    fx_session: AsyncSession,
) -> None:
    """Blended and ECB rates stay separate; revising a rate records audit metadata."""
    repo = FxRepository(fx_session)
    blended = FrankfurterRateObservation(
        base_currency="USD",
        quote_currency="INR",
        rate_date=date(2026, 12, 9),
        rate=Decimal("92.44"),
        source_mode=FxSourceMode.FRANKFURTER_BLENDED,
    )
    ecb = FrankfurterRateObservation(
        base_currency="USD",
        quote_currency="INR",
        rate_date=date(2026, 12, 9),
        rate=Decimal("92.50"),
        source_mode=FxSourceMode.FRANKFURTER_ECB,
        source_provider="ecb",
        source_observation_date=date(2026, 12, 9),
    )

    assert await repo.upsert_rate(blended) == "inserted"
    assert await repo.upsert_rate(ecb) == "inserted"
    assert await repo.upsert_rate(blended) == "unchanged"

    # Revise blended rate -> must update and keep revision history, without touching ECB
    revised = blended.model_copy(update={"rate": Decimal("92.48")})
    assert await repo.upsert_rate(revised) == "updated"
    await fx_session.commit()

    stored_blended = await repo.get_latest_rate(
        base_currency="USD", quote_currency="INR", source_mode=FxSourceMode.FRANKFURTER_BLENDED
    )
    stored_ecb = await repo.get_latest_rate(
        base_currency="USD", quote_currency="INR", source_mode=FxSourceMode.FRANKFURTER_ECB
    )
    assert stored_blended is not None and stored_blended.rate == Decimal("92.48")
    assert "revisions" in stored_blended.provider_metadata
    assert stored_ecb is not None and stored_ecb.rate == Decimal("92.50")


async def test_chunked_historical_sync_idempotency_and_partial_failure(
    fx_session: AsyncSession,
) -> None:
    """Historical sync chunks date ranges, stays idempotent, and handles partial failures."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        if request.url.path == "/v2/rates":
            calls += 1
            if calls == 2:
                return httpx.Response(500, text="Chunk 2 failure")
            return httpx.Response(
                200,
                json=[
                    {"date": "2026-12-01", "base": "USD", "quote": "INR", "rate": 92.10},
                    {"date": "2026-12-01", "base": "USD", "quote": "EUR", "rate": 0.92},
                ],
            )
        return httpx.Response(200, json=[])

    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
        FRANKFURTER_ENABLED=True,
        FRANKFURTER_SYNC_BATCH_SIZE=2,
        FRANKFURTER_MAX_RETRIES=0,
    )
    http_client = httpx.AsyncClient(
        base_url="https://api.frankfurter.dev",
        transport=httpx.MockTransport(handler),
    )
    provider = FrankfurterProvider(
        settings=settings, client=FrankfurterClient(http_client=http_client, max_retries=0)
    )
    service = FxIngestionService(
        session=fx_session,
        provider=provider,
        settings=settings,
        policy_service=make_test_policy_service(),
    )

    # 4-day range with batch size 2 -> 2 chunks; chunk 2 fails -> PARTIAL_FAILURE
    run1 = await service.sync_historical_rates(
        base_currency="USD",
        quote_currencies=["INR", "EUR"],
        from_date=date(2026, 12, 1),
        to_date=date(2026, 12, 4),
    )
    assert run1.status == DiscoveryRunStatus.PARTIAL_FAILURE.value
    assert run1.rates_inserted == 2

    # No weekend/holiday forward-fill: Dec 2 has 0 rows in DB
    total_rows = (
        await fx_session.execute(select(func.count()).select_from(FxReferenceRate))
    ).scalar_one()
    assert total_rows == 2

    # Re-running chunk 1 is idempotent (0 new inserts)
    calls = 0
    run2 = await service.sync_historical_rates(
        base_currency="USD",
        quote_currencies=["INR", "EUR"],
        from_date=date(2026, 12, 1),
        to_date=date(2026, 12, 1),
    )
    assert run2.status == DiscoveryRunStatus.COMPLETED.value
    assert run2.rates_inserted == 0
    assert run2.rates_updated == 0

    await http_client.aclose()

