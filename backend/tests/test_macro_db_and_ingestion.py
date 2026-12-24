"""Database & ingestion tests for macro_series, macro_observations, and revisions."""

from datetime import date
from decimal import Decimal
import os

import httpx
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.macro.ingestion import MacroIngestionService
from app.macro.models import (
    MacroObservation,
    MacroObservationRevision,
    MacroSeries,
    MacroSyncRun,
)
from app.macro.repository import MacroRepository
from app.market_data.domain.enums import DiscoveryRunStatus
from app.market_data.providers.fred.client import FredClient
from app.market_data.providers.fred.provider import FredProvider
from tests.conftest import make_test_policy_service

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)


@pytest.fixture
async def macro_session() -> AsyncSession:
    """Provide async PostgreSQL session with post-test cleanup."""
    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        try:
            yield session
        finally:
            await session.rollback()
            await session.execute(delete(MacroObservationRevision))
            await session.execute(delete(MacroObservation))
            await session.execute(delete(MacroSyncRun))
            await session.execute(delete(MacroSeries))
            await session.commit()
    await engine.dispose()


async def test_macro_ingestion_idempotency_missing_values_and_revisions(
    macro_session: AsyncSession,
) -> None:
    """Ingestion stores missing '.' as None, stays idempotent, and records revisions."""
    obs_val = "28000.123"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/fred/series":
            return httpx.Response(
                200,
                json={
                    "seriess": [
                        {
                            "id": "GDPC1",
                            "title": "Real Gross Domestic Product",
                            "frequency": "Quarterly",
                            "frequency_short": "Q",
                            "units": "Billions of Chained 2017 Dollars",
                            "units_short": "Bil. of Chn. 2017 $",
                            "seasonal_adjustment": "Seasonally Adjusted Annual Rate",
                            "seasonal_adjustment_short": "SAAR",
                        }
                    ]
                },
            )
        if request.url.path == "/fred/series/observations":
            return httpx.Response(
                200,
                json={
                    "realtime_start": "2026-12-10",
                    "realtime_end": "2026-12-10",
                    "units": "lin",
                    "output_type": 1,
                    "count": 2,
                    "offset": 0,
                    "limit": 10000,
                    "observations": [
                        {"date": "2026-07-01", "value": obs_val, "realtime_start": "2026-12-10", "realtime_end": "2026-12-10"},
                        {"date": "2026-10-01", "value": ".", "realtime_start": "2026-12-10", "realtime_end": "2026-12-10"},
                    ],
                },
            )
        return httpx.Response(404, json={})

    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
        FRED_ENABLED=True,
        FRED_API_KEY="test_key",
    )
    http_client = httpx.AsyncClient(
        base_url="https://api.stlouisfed.org/fred",
        transport=httpx.MockTransport(handler),
    )
    provider = FredProvider(
        settings=settings, client=FredClient(api_key="test_key", http_client=http_client)
    )
    service = MacroIngestionService(
        session=macro_session,
        provider=provider,
        settings=settings,
        policy_service=make_test_policy_service(["FRED"]),
    )

    run1 = await service.sync_series(series_ids=["GDPC1"], incremental=False)
    assert run1.status == DiscoveryRunStatus.COMPLETED.value
    assert run1.records_inserted == 2

    repo = MacroRepository(macro_session)
    latest = await repo.get_latest_observation("GDPC1", include_missing=False)
    assert latest is not None and latest.value == Decimal("28000.123")
    latest_any = await repo.get_latest_observation("GDPC1", include_missing=True)
    assert latest_any is not None and latest_any.is_missing is True and latest_any.value is None

    # Repeated identical sync -> 0 inserts, 0 revisions
    run2 = await service.sync_series(series_ids=["GDPC1"], incremental=False)
    assert run2.records_inserted == 0
    assert run2.records_updated == 0

    # Revised value on 2026-07-01 -> records revision in macro_observation_revisions
    obs_val = "28150.500"
    run3 = await service.sync_series(series_ids=["GDPC1"], incremental=False)
    assert run3.records_updated == 1

    revisions = await repo.list_revisions(series_id="GDPC1")
    assert len(revisions) == 1
    assert revisions[0].previous_value == Decimal("28000.123")
    assert revisions[0].new_value == Decimal("28150.500")
    assert revisions[0].observation_date == date(2026, 7, 1)

    await http_client.aclose()


async def test_macro_batch_partial_failure_preserves_valid_series(
    macro_session: AsyncSession,
) -> None:
    """Partial batch failure records PARTIAL_FAILURE while keeping valid series."""

    def handler(request: httpx.Request) -> httpx.Response:
        sid = request.url.params.get("series_id")
        if sid == "BAD_SERIES":
            return httpx.Response(400, json={"error_message": "Series does not exist"})
        if request.url.path == "/fred/series":
            return httpx.Response(
                200,
                json={
                    "seriess": [
                        {
                            "id": "DFF",
                            "title": "Effective Fed Funds",
                            "frequency": "Daily",
                            "frequency_short": "D",
                            "units": "Percent",
                            "units_short": "%",
                            "seasonal_adjustment": "NSA",
                            "seasonal_adjustment_short": "NSA",
                        }
                    ]
                },
            )
        if request.url.path == "/fred/series/observations":
            return httpx.Response(
                200,
                json={
                    "realtime_start": "2026-12-10",
                    "realtime_end": "2026-12-10",
                    "count": 1,
                    "observations": [{"date": "2026-12-09", "value": "4.33"}],
                },
            )
        return httpx.Response(404, json={})

    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
        FRED_ENABLED=True,
        FRED_API_KEY="test_key",
    )
    http_client = httpx.AsyncClient(
        base_url="https://api.stlouisfed.org/fred",
        transport=httpx.MockTransport(handler),
    )
    provider = FredProvider(
        settings=settings, client=FredClient(api_key="test_key", http_client=http_client)
    )
    service = MacroIngestionService(
        session=macro_session,
        provider=provider,
        settings=settings,
        policy_service=make_test_policy_service(["FRED"]),
    )

    run = await service.sync_series(series_ids=["DFF", "BAD_SERIES"], incremental=False)
    assert run.status == DiscoveryRunStatus.PARTIAL_FAILURE.value
    assert run.records_inserted == 1
    assert (await macro_session.execute(select(func.count()).select_from(MacroObservation))).scalar_one() == 1
    await http_client.aclose()

