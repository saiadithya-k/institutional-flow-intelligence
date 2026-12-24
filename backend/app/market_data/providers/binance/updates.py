"""Keeps the saved Binance candles current."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.entitlements.policy import DataAccessPolicyService
from app.market_data.providers.binance.ingestion import BinanceIngestionService
from app.market_data.providers.binance.provider import BinanceSpotProvider


async def update_binance_candles(
    factory: async_sessionmaker[AsyncSession],
    *,
    provider: BinanceSpotProvider,
    settings: Settings,
    policy_service: DataAccessPolicyService,
) -> dict[str, Any]:
    """Load candles since the last saved one. The first run loads BINANCE_HISTORICAL_DAYS."""
    async with factory() as session:
        return await BinanceIngestionService(
            session=session, provider=provider, settings=settings, policy_service=policy_service
        ).sync_historical_candles()
