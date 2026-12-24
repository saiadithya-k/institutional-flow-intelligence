"""Keeps the saved exchange rates up to date."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.entitlements.policy import DataAccessPolicyService
from app.market_data.fx.ingestion import FxIngestionService
from app.market_data.fx.models import FxSyncRun
from app.market_data.providers.frankfurter.provider import FrankfurterProvider

UPDATE_EVERY = timedelta(hours=6)
# Rates are sometimes corrected after they are published.
RECHECK_DAYS = 7


async def update_fx_rates(
    factory: async_sessionmaker[AsyncSession],
    *,
    provider: FrankfurterProvider,
    settings: Settings,
    policy_service: DataAccessPolicyService,
) -> FxSyncRun | None:
    """Load new rates, unless that was done in the last few hours. The first run loads the history."""
    base = settings.FRANKFURTER_INITIAL_BASE_CURRENCY.upper()
    quotes = {q.upper() for q in settings.FRANKFURTER_INITIAL_QUOTE_CURRENCIES} - {base}
    async with factory() as session:
        runs = await session.scalars(
            select(FxSyncRun)
            .where(
                FxSyncRun.status == "COMPLETED",
                FxSyncRun.base_currency == base,
                FxSyncRun.source_provider.is_(None),
            )
            .order_by(FxSyncRun.to_date.desc(), FxSyncRun.completed_at.desc())
            .limit(50)
        )
        last = next((r for r in runs if quotes <= set(r.quote_currencies)), None)
        if last is not None and last.completed_at and datetime.now(timezone.utc) - last.completed_at < UPDATE_EVERY:
            return None
        service = FxIngestionService(
            session=session, provider=provider, settings=settings, policy_service=policy_service
        )
        from_date = last.to_date - timedelta(days=RECHECK_DAYS) if last is not None else None
        if last is None:
            await service.refresh_currencies()
        return await service.sync_historical_rates(from_date=from_date)
