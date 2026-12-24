"""Twelve Data historical ingestion service into source-aware MarketCandle & Redis."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import logging
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.core.config import Settings
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.providers.twelve_data.constants import (
    TWELVE_DATA_DEFAULT_FEED,
    TWELVE_DATA_PROVIDER_CODE,
)
from app.market_data.providers.twelve_data.provider import TwelveDataProvider
from app.market_data.timeseries.models import MarketCandle

logger = logging.getLogger(__name__)


class TwelveDataIngestionService:
    """Controlled historical candle ingestion for Twelve Data."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        provider: TwelveDataProvider,
        settings: Settings,
        redis_client: Redis | None = None,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.session = session
        self.provider = provider
        self.settings = settings
        self.redis = redis_client
        self.policy_service = policy_service

    async def _resolve_instrument(self, symbol: str, exchange_code: str) -> Instrument:
        stmt = (
            select(Instrument)
            .join(Instrument.exchange)
            .where(
                Exchange.exchange_code == exchange_code.strip().upper(),
                Instrument.symbol == symbol.strip().upper(),
            )
        )
        inst = (await self.session.execute(stmt)).scalar_one_or_none()
        if inst is None:
            raise ValueError(
                f"Instrument '{symbol}' on '{exchange_code}' not found in Instrument Master."
            )
        return inst

    async def sync_historical_bars(
        self,
        *,
        symbols: list[str] | None = None,
        exchange_code: str = "NASDAQ",
        timeframe: str = "1d",
        days: int = 30,
    ) -> dict[str, Any]:
        enforce_shared_pipeline_access(
            self.policy_service,
            TWELVE_DATA_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        targets = [
            s.strip().upper()
            for s in (symbols or self.settings.TWELVE_DATA_WATCHLIST)
            if s.strip()
        ][: self.settings.TWELVE_DATA_MAX_SYMBOLS_PER_BATCH]

        end_dt = datetime.now(timezone.utc)
        start_dt = end_dt - timedelta(days=days)
        fetched = 0
        inserted = 0
        errors: list[str] = []
        correlation_id = str(uuid4())

        for sym in targets:
            try:
                inst = await self._resolve_instrument(sym, exchange_code)
                bars = await self.provider.fetch_time_series(
                    symbol=sym,
                    timeframe=timeframe,
                    exchange=exchange_code,
                    start_date=start_dt,
                    end_date=end_dt,
                    outputsize=min(days * 24 if timeframe == "1h" else days + 5, 5000),
                )
                ingested_at = datetime.now(timezone.utc)
                rows = [
                    {
                        "instrument_id": inst.id,
                        "timeframe": timeframe,
                        "open_time": b.open_time,
                        "provider_code": TWELVE_DATA_PROVIDER_CODE,
                        "feed": TWELVE_DATA_DEFAULT_FEED,
                        "close_time": b.open_time,
                        "open": b.open,
                        "high": b.high,
                        "low": b.low,
                        "close": b.close,
                        "base_volume": b.volume,
                        "quote_volume": Decimal("0"),
                        "trade_count": 0,
                        "exchange_code": exchange_code.upper(),
                        "original_symbol": sym,
                        "entitlement_tier": b.entitlement_tier,
                        "source_type": "HISTORICAL_REST",
                        "validation_status": "VALIDATED",
                        "ingestion_timestamp": ingested_at,
                        "raw_metadata": b.raw_metadata,
                    }
                    for b in bars
                ]
                fetched += len(rows)
                if rows:
                    stmt = (
                        pg_insert(MarketCandle)
                        .values(rows)
                        .on_conflict_do_nothing(
                            index_elements=[
                                "instrument_id",
                                "timeframe",
                                "open_time",
                                "provider_code",
                                "feed",
                            ]
                        )
                    )
                    res = await self.session.execute(stmt)
                    inserted += int(res.rowcount or 0)
                    if self.redis is not None:
                        evt = AgentEvent(
                            event_type=EventType.MARKET_DATA_TWELVE_DATA_RECEIVED,
                            correlation_id=correlation_id,
                            source_agent_id=TWELVE_DATA_PROVIDER_CODE,
                            idempotency_key=f"td:{inst.id}:{timeframe}:{bars[0].open_time.isoformat()}",
                            payload={
                                "provider_code": TWELVE_DATA_PROVIDER_CODE,
                                "instrument_id": inst.id,
                                "symbol": sym,
                                "feed": TWELVE_DATA_DEFAULT_FEED,
                                "timeframe": timeframe,
                                "count": len(rows),
                                "ingestion_timestamp": ingested_at.isoformat(),
                            },
                        )
                        try:
                            await self.redis.xadd(evt.stream_name, evt.to_stream_fields(), maxlen=10000, approximate=True)
                        except Exception as r_exc:
                            logger.warning("Redis publish failed for Twelve Data: %s", r_exc)
            except Exception as exc:
                errors.append(f"{sym}: {exc}")

        await self.session.commit()
        return {
            "provider_code": TWELVE_DATA_PROVIDER_CODE,
            "symbols": targets,
            "timeframe": timeframe,
            "bars_fetched": fetched,
            "bars_inserted": inserted,
            "errors": errors,
        }
