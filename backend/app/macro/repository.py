"""Async SQLAlchemy repository for macroeconomic series, observations, and revisions."""

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.macro.models import (
    MacroObservation,
    MacroObservationRevision,
    MacroSeries,
    MacroSyncRun,
)
from app.market_data.providers.fred.schemas import (
    FredObservationItem,
    FredSeriesMetadata,
)


class MacroRepository:
    """Data-access layer for macro_series, macro_observations, revisions, and sync runs."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_series(self, meta: FredSeriesMetadata) -> MacroSeries:
        """Idempotently upsert series metadata without deleting omitted fields."""
        existing = await self.session.get(MacroSeries, meta.series_id)
        if existing is None:
            series = MacroSeries(
                series_id=meta.series_id,
                title=meta.title,
                frequency=meta.frequency,
                frequency_short=meta.frequency_short,
                units=meta.units,
                units_short=meta.units_short,
                seasonal_adjustment=meta.seasonal_adjustment,
                seasonal_adjustment_short=meta.seasonal_adjustment_short,
                observation_start=meta.observation_start,
                observation_end=meta.observation_end,
                popularity=meta.popularity,
                provider_last_updated=meta.last_updated,
                source_metadata=meta.raw_metadata,
                active=True,
            )
            self.session.add(series)
            await self.session.flush()
            return series

        existing.title = meta.title
        existing.frequency = meta.frequency
        existing.frequency_short = meta.frequency_short
        existing.units = meta.units
        existing.units_short = meta.units_short
        existing.seasonal_adjustment = meta.seasonal_adjustment
        existing.seasonal_adjustment_short = meta.seasonal_adjustment_short
        if meta.observation_start is not None:
            existing.observation_start = meta.observation_start
        if meta.observation_end is not None:
            existing.observation_end = meta.observation_end
        if meta.popularity is not None:
            existing.popularity = meta.popularity
        if meta.last_updated is not None:
            existing.provider_last_updated = meta.last_updated
        if meta.raw_metadata:
            existing.source_metadata = meta.raw_metadata
        await self.session.flush()
        return existing

    async def get_series(self, series_id: str) -> MacroSeries | None:
        return await self.session.get(MacroSeries, series_id.strip().upper())

    async def list_series(self, *, active_only: bool = True) -> list[MacroSeries]:
        stmt = select(MacroSeries)
        if active_only:
            stmt = stmt.where(MacroSeries.active.is_(True))
        stmt = stmt.order_by(MacroSeries.series_id.asc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def upsert_observation(
        self,
        obs: FredObservationItem,
        *,
        units: str,
        frequency: str,
        transformation: str = "lin",
        provider_code: str = "fred",
    ) -> str:
        """Upsert an observation and record a MacroObservationRevision if value changed.

        Returns 'inserted', 'revised', or 'unchanged'.
        """
        now = datetime.now(timezone.utc)
        stmt = select(MacroObservation).where(
            MacroObservation.series_id == obs.series_id,
            MacroObservation.observation_date == obs.observation_date,
            MacroObservation.realtime_start == obs.realtime_start,
            MacroObservation.realtime_end == obs.realtime_end,
            MacroObservation.transformation == transformation,
        )
        existing = (await self.session.execute(stmt)).scalar_one_or_none()

        if existing is None:
            self.session.add(
                MacroObservation(
                    series_id=obs.series_id,
                    observation_date=obs.observation_date,
                    value=obs.value,
                    is_missing=obs.is_missing,
                    realtime_start=obs.realtime_start,
                    realtime_end=obs.realtime_end,
                    units=units,
                    frequency=frequency,
                    transformation=transformation,
                    provider_code=provider_code,
                    ingestion_timestamp=now,
                    provider_metadata=obs.raw_metadata,
                )
            )
            await self.session.flush()
            return "inserted"

        changed = (
            existing.is_missing != obs.is_missing
            or existing.value != obs.value
        )
        if changed:
            self.session.add(
                MacroObservationRevision(
                    series_id=obs.series_id,
                    observation_date=obs.observation_date,
                    previous_value=existing.value,
                    new_value=obs.value,
                    previous_is_missing=existing.is_missing,
                    new_is_missing=obs.is_missing,
                    realtime_start=obs.realtime_start,
                    realtime_end=obs.realtime_end,
                    vintage_date=obs.realtime_start,
                    detected_at=now,
                    source_metadata=obs.raw_metadata,
                )
            )
            existing.value = obs.value
            existing.is_missing = obs.is_missing
            existing.ingestion_timestamp = now
            existing.provider_metadata = obs.raw_metadata
            await self.session.flush()
            return "revised"

        return "unchanged"

    async def get_latest_observation(
        self,
        series_id: str,
        *,
        include_missing: bool = False,
    ) -> MacroObservation | None:
        stmt = select(MacroObservation).where(
            MacroObservation.series_id == series_id.strip().upper()
        )
        if not include_missing:
            stmt = stmt.where(MacroObservation.is_missing.is_(False))
        stmt = stmt.order_by(desc(MacroObservation.observation_date)).limit(1)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_latest_observation_date(self, series_id: str) -> date | None:
        stmt = select(func.max(MacroObservation.observation_date)).where(
            MacroObservation.series_id == series_id.strip().upper()
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_observations(
        self,
        *,
        series_id: str,
        start_date: date | None = None,
        end_date: date | None = None,
        page: int = 1,
        page_size: int = 200,
    ) -> tuple[list[MacroObservation], int]:
        stmt = select(MacroObservation).where(
            MacroObservation.series_id == series_id.strip().upper()
        )
        if start_date:
            stmt = stmt.where(MacroObservation.observation_date >= start_date)
        if end_date:
            stmt = stmt.where(MacroObservation.observation_date <= end_date)

        total = int(
            (await self.session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = list(
            (
                await self.session.execute(
                    stmt.order_by(desc(MacroObservation.observation_date))
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

    async def list_non_missing_asc(
        self,
        *,
        series_id: str,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[MacroObservation]:
        """Return non-missing observations ordered ascending by observation_date."""
        stmt = select(MacroObservation).where(
            MacroObservation.series_id == series_id.strip().upper(),
            MacroObservation.is_missing.is_(False),
            MacroObservation.value.is_not(None),
        )
        if start_date:
            stmt = stmt.where(MacroObservation.observation_date >= start_date)
        if end_date:
            stmt = stmt.where(MacroObservation.observation_date <= end_date)
        stmt = stmt.order_by(MacroObservation.observation_date.asc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_revisions(
        self, *, series_id: str, limit: int = 100
    ) -> list[MacroObservationRevision]:
        stmt = (
            select(MacroObservationRevision)
            .where(MacroObservationRevision.series_id == series_id.strip().upper())
            .order_by(desc(MacroObservationRevision.detected_at))
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_sync_runs(
        self, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[MacroSyncRun], int]:
        total = int(
            (await self.session.execute(select(func.count()).select_from(MacroSyncRun))).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = list(
            (
                await self.session.execute(
                    select(MacroSyncRun)
                    .order_by(desc(MacroSyncRun.id))
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

