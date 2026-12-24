"""Async SQLAlchemy repository for FX currencies, reference rates, and sync runs."""

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.market_data.fx.models import FxCurrency, FxReferenceRate, FxSyncRun
from app.market_data.providers.frankfurter.constants import (
    FRANKFURTER_PROVIDER_CODE,
    FxSourceMode,
)
from app.market_data.providers.frankfurter.schemas import (
    FrankfurterCurrencyItem,
    FrankfurterRateObservation,
)


class FxRepository:
    """Data-access layer for FX currency catalogue, reference rates, and sync runs."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_currencies(self, items: list[FrankfurterCurrencyItem]) -> int:
        """Idempotently upsert currencies without deleting omitted entries."""
        now = datetime.now(timezone.utc)
        count = 0
        for item in items:
            existing = await self.session.get(FxCurrency, item.iso_code)
            if existing is None:
                self.session.add(
                    FxCurrency(
                        currency_code=item.iso_code,
                        currency_name=item.name,
                        symbol=item.symbol,
                        iso_numeric=item.iso_numeric,
                        currency_type=item.currency_type,
                        provider_metadata=item.raw_metadata,
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                )
            else:
                existing.currency_name = item.name
                if item.symbol is not None:
                    existing.symbol = item.symbol
                if item.iso_numeric is not None:
                    existing.iso_numeric = item.iso_numeric
                if item.currency_type is not None:
                    existing.currency_type = item.currency_type
                if item.raw_metadata:
                    existing.provider_metadata = item.raw_metadata
                existing.last_seen_at = now
            count += 1
        await self.session.flush()
        return count

    async def list_currencies(self) -> list[FxCurrency]:
        stmt = select(FxCurrency).order_by(FxCurrency.currency_code.asc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def upsert_rate(
        self,
        obs: FrankfurterRateObservation,
        *,
        provider_code: str = FRANKFURTER_PROVIDER_CODE,
    ) -> str:
        """Upsert a daily reference rate, preserving revision audit trail if rate changes.

        Returns 'inserted', 'updated', or 'unchanged'.
        """
        now = datetime.now(timezone.utc)
        stmt = select(FxReferenceRate).where(
            FxReferenceRate.base_currency == obs.base_currency,
            FxReferenceRate.quote_currency == obs.quote_currency,
            FxReferenceRate.rate_date == obs.rate_date,
            FxReferenceRate.provider_code == provider_code,
            FxReferenceRate.source_mode == obs.source_mode.value,
        )
        existing = (await self.session.execute(stmt)).scalar_one_or_none()

        meta: dict[str, Any] = dict(obs.raw_metadata)
        if obs.contributing_providers:
            meta["contributing_providers"] = [
                {
                    "key": cp.key,
                    "observation_date": cp.observation_date.isoformat()
                    if cp.observation_date
                    else None,
                    "rate": str(cp.rate),
                    "excluded": cp.excluded,
                }
                for cp in obs.contributing_providers
            ]

        if existing is None:
            self.session.add(
                FxReferenceRate(
                    base_currency=obs.base_currency,
                    quote_currency=obs.quote_currency,
                    rate_date=obs.rate_date,
                    provider_code=provider_code,
                    source_mode=obs.source_mode.value,
                    rate=obs.rate,
                    source_provider=obs.source_provider,
                    source_observation_date=obs.source_observation_date,
                    provider_metadata=meta,
                    ingestion_timestamp=now,
                )
            )
            await self.session.flush()
            return "inserted"

        if existing.rate != obs.rate:
            prev_meta = dict(existing.provider_metadata or {})
            revisions = list(prev_meta.get("revisions", []))
            revisions.append(
                {
                    "previous_rate": str(existing.rate),
                    "new_rate": str(obs.rate),
                    "revised_at": now.isoformat(),
                }
            )
            meta["revisions"] = revisions
            existing.rate = obs.rate
            existing.source_provider = obs.source_provider
            existing.source_observation_date = obs.source_observation_date
            existing.provider_metadata = meta
            existing.ingestion_timestamp = now
            await self.session.flush()
            return "updated"

        return "unchanged"

    async def get_latest_rate(
        self,
        *,
        base_currency: str,
        quote_currency: str,
        source_mode: FxSourceMode = FxSourceMode.FRANKFURTER_BLENDED,
        provider_code: str = FRANKFURTER_PROVIDER_CODE,
    ) -> FxReferenceRate | None:
        stmt = (
            select(FxReferenceRate)
            .where(
                FxReferenceRate.base_currency == base_currency.upper(),
                FxReferenceRate.quote_currency == quote_currency.upper(),
                FxReferenceRate.provider_code == provider_code,
                FxReferenceRate.source_mode == source_mode.value,
            )
            .order_by(desc(FxReferenceRate.rate_date))
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_rate_as_of(
        self,
        *,
        base_currency: str,
        quote_currency: str,
        as_of_date: date,
        source_mode: FxSourceMode = FxSourceMode.FRANKFURTER_BLENDED,
        provider_code: str = FRANKFURTER_PROVIDER_CODE,
    ) -> FxReferenceRate | None:
        """Return latest available observation on or before as_of_date (no forward-fill)."""
        stmt = (
            select(FxReferenceRate)
            .where(
                FxReferenceRate.base_currency == base_currency.upper(),
                FxReferenceRate.quote_currency == quote_currency.upper(),
                FxReferenceRate.provider_code == provider_code,
                FxReferenceRate.source_mode == source_mode.value,
                FxReferenceRate.rate_date <= as_of_date,
            )
            .order_by(desc(FxReferenceRate.rate_date))
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_history(
        self,
        *,
        base_currency: str,
        quote_currency: str | None = None,
        source_mode: FxSourceMode | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        page: int = 1,
        page_size: int = 100,
    ) -> tuple[list[FxReferenceRate], int]:
        stmt = select(FxReferenceRate).where(
            FxReferenceRate.base_currency == base_currency.upper()
        )
        if quote_currency:
            stmt = stmt.where(FxReferenceRate.quote_currency == quote_currency.upper())
        if source_mode:
            stmt = stmt.where(FxReferenceRate.source_mode == source_mode.value)
        if from_date:
            stmt = stmt.where(FxReferenceRate.rate_date >= from_date)
        if to_date:
            stmt = stmt.where(FxReferenceRate.rate_date <= to_date)

        total = int(
            (await self.session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = list(
            (
                await self.session.execute(
                    stmt.order_by(desc(FxReferenceRate.rate_date), FxReferenceRate.quote_currency.asc())
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

    async def get_sync_run(self, run_id: int) -> FxSyncRun | None:
        return await self.session.get(FxSyncRun, run_id)

    async def list_sync_runs(
        self, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[FxSyncRun], int]:
        total = int(
            (await self.session.execute(select(func.count()).select_from(FxSyncRun))).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = list(
            (
                await self.session.execute(
                    select(FxSyncRun)
                    .order_by(desc(FxSyncRun.id))
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

