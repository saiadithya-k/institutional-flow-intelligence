"""Alpaca historical bar & quote ingestion service into TimescaleDB and Redis."""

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
from app.market_data.providers.alpaca.constants import (
    ALPACA_BASIC_DELAY_MINUTES,
    ALPACA_BASIC_FEED,
    ALPACA_PROVIDER_CODE,
)
from app.market_data.providers.alpaca.provider import AlpacaProvider
from app.market_data.timeseries.models import MarketCandle, MarketQuote

logger = logging.getLogger(__name__)


class AlpacaIngestionService:
    """Controlled historical bar & quote ingestion for Alpaca (IEX Basic plan)."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        provider: AlpacaProvider,
        settings: Settings,
        redis_client: Redis | None = None,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.session = session
        self.provider = provider
        self.settings = settings
        self.redis = redis_client
        self.policy_service = policy_service

    async def _resolve_us_instrument(self, symbol: str) -> Instrument:
        stmt = (
            select(Instrument)
            .join(Instrument.exchange)
            .where(
                Exchange.exchange_code.in_(["NASDAQ", "NYSE"]),
                Instrument.symbol == symbol.strip().upper(),
            )
        )
        inst = (await self.session.execute(stmt)).scalars().first()
        if inst is None:
            raise ValueError(
                f"US equity instrument '{symbol}' not found in Instrument Master."
            )
        return inst

    async def sync_historical_bars(
        self,
        *,
        symbols: list[str] | None = None,
        timeframe: str = "1d",
        days: int = 30,
    ) -> dict[str, Any]:
        enforce_shared_pipeline_access(
            self.policy_service,
            ALPACA_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        targets = [
            s.strip().upper()
            for s in (symbols or self.settings.ALPACA_WATCHLIST)
            if s.strip()
        ]
        # Respect Basic plan 15-minute historical restriction
        end_dt = datetime.now(timezone.utc) - timedelta(minutes=ALPACA_BASIC_DELAY_MINUTES + 1)
        start_dt = end_dt - timedelta(days=days)
        correlation_id = str(uuid4())

        inst_map: dict[str, Instrument] = {}
        errors: list[str] = []
        valid_symbols: list[str] = []
        for sym in targets:
            try:
                inst_map[sym] = await self._resolve_us_instrument(sym)
                valid_symbols.append(sym)
            except Exception as exc:
                errors.append(str(exc))

        fetched = 0
        inserted = 0
        if valid_symbols:
            bars = await self.provider.fetch_historical_bars(
                symbols=valid_symbols,
                timeframe=timeframe,
                start=start_dt,
                end=end_dt,
                feed=ALPACA_BASIC_FEED,
            )
            ingested_at = datetime.now(timezone.utc)
            rows = []
            for b in bars:
                inst = inst_map[b.symbol]
                rows.append(
                    {
                        "instrument_id": inst.id,
                        "timeframe": timeframe,
                        "open_time": b.open_time,
                        "provider_code": ALPACA_PROVIDER_CODE,
                        "feed": ALPACA_BASIC_FEED,
                        "close_time": b.open_time,
                        "open": b.open,
                        "high": b.high,
                        "low": b.low,
                        "close": b.close,
                        "base_volume": b.volume,
                        "quote_volume": Decimal("0"),
                        "trade_count": b.trade_count or 0,
                        "exchange_code": "US",
                        "original_symbol": b.symbol,
                        "entitlement_tier": b.entitlement_tier,
                        "source_type": "HISTORICAL_REST",
                        "validation_status": "VALIDATED",
                        "ingestion_timestamp": ingested_at,
                        "raw_metadata": b.raw_metadata,
                    }
                )
            fetched = len(rows)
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
                inserted = int(res.rowcount or 0)
                if self.redis is not None:
                    evt = AgentEvent(
                        event_type=EventType.MARKET_DATA_ALPACA_RECEIVED,
                        correlation_id=correlation_id,
                        source_agent_id=ALPACA_PROVIDER_CODE,
                        idempotency_key=f"alpaca:{timeframe}:{bars[0].open_time.isoformat()}",
                        payload={
                            "provider_code": ALPACA_PROVIDER_CODE,
                            "feed": ALPACA_BASIC_FEED,
                            "timeframe": timeframe,
                            "symbols": valid_symbols,
                            "count": len(rows),
                            "ingestion_timestamp": ingested_at.isoformat(),
                        },
                    )
                    try:
                        await self.redis.xadd(evt.stream_name, evt.to_stream_fields(), maxlen=10000, approximate=True)
                    except Exception as r_exc:
                        logger.warning("Redis publish failed for Alpaca: %s", r_exc)

        await self.session.commit()
        return {
            "provider_code": ALPACA_PROVIDER_CODE,
            "feed": ALPACA_BASIC_FEED,
            "symbols": valid_symbols,
            "timeframe": timeframe,
            "bars_fetched": fetched,
            "bars_inserted": inserted,
            "errors": errors,
        }

    async def sync_latest_quotes(self, *, symbols: list[str] | None = None) -> dict[str, Any]:
        enforce_shared_pipeline_access(
            self.policy_service,
            ALPACA_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        targets = [
            s.strip().upper()
            for s in (symbols or self.settings.ALPACA_WATCHLIST)
            if s.strip()
        ]
        inst_map: dict[str, Instrument] = {}
        for sym in targets:
            inst_map[sym] = await self._resolve_us_instrument(sym)

        quotes = await self.provider.fetch_latest_quotes(symbols=targets, feed=ALPACA_BASIC_FEED)
        ingested_at = datetime.now(timezone.utc)
        rows = [
            {
                "instrument_id": inst_map[sym].id,
                "provider_code": ALPACA_PROVIDER_CODE,
                "feed": ALPACA_BASIC_FEED,
                "source_timestamp": q.source_timestamp,
                "bid_price": q.bid_price,
                "ask_price": q.ask_price,
                "bid_size": q.bid_size,
                "ask_size": q.ask_size,
                "exchange_code": "US",
                "original_symbol": sym,
                "entitlement_tier": q.entitlement_tier,
                "validation_status": "VALIDATED",
                "ingestion_timestamp": ingested_at,
                "raw_metadata": q.raw_metadata,
            }
            for sym, q in quotes.items()
        ]
        inserted = 0
        if rows:
            stmt = (
                pg_insert(MarketQuote)
                .values(rows)
                .on_conflict_do_nothing(
                    index_elements=["instrument_id", "provider_code", "feed", "source_timestamp"]
                )
            )
            res = await self.session.execute(stmt)
            inserted = int(res.rowcount or 0)
            await self.session.commit()

        return {
            "provider_code": ALPACA_PROVIDER_CODE,
            "feed": ALPACA_BASIC_FEED,
            "quotes_fetched": len(quotes),
            "quotes_inserted": inserted,
        }
