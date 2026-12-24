"""Historical OHLCV & trade ingestion service for Binance Spot."""

from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import EventType
from app.core.config import Settings
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.market_data.domain.enums import Market
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.providers.binance.constants import (
    BINANCE_EXCHANGE_CODE,
    BINANCE_PROVIDER_CODE,
    INTERVAL_MILLISECONDS,
    MAX_KLINES_PER_REQUEST,
    SUPPORTED_KLINE_INTERVALS,
)
from app.market_data.providers.binance.events import BinanceEventPublisher
from app.market_data.providers.binance.provider import BinanceSpotProvider
from app.market_data.providers.binance.schemas import BinanceKline, BinanceTrade
from app.market_data.timeseries.models import MarketCandle, MarketTrade

logger = logging.getLogger(__name__)


_CHANGES_UNTIL_CLOSE = (
    "open",
    "high",
    "low",
    "close",
    "base_volume",
    "quote_volume",
    "trade_count",
    "taker_buy_base_volume",
    "taker_buy_quote_volume",
    "raw_metadata",
    "ingestion_timestamp",
)


class BinanceIngestionService:
    """Coordinates historical candle/trade ingestion into TimescaleDB and Redis."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        provider: BinanceSpotProvider,
        settings: Settings,
        event_publisher: BinanceEventPublisher | None = None,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.session = session
        self.provider = provider
        self.settings = settings
        self.event_publisher = event_publisher
        self.policy_service = policy_service

    async def _resolve_binance_instrument(self, symbol: str) -> Instrument:
        normalized = symbol.strip().upper()
        stmt = (
            select(Instrument)
            .join(Instrument.exchange)
            .where(
                Exchange.exchange_code == BINANCE_EXCHANGE_CODE,
                Instrument.symbol == normalized,
                Instrument.market == Market.CRYPTO.value,
            )
        )
        instrument = (await self.session.execute(stmt)).scalar_one_or_none()
        if instrument is None:
            raise ValueError(
                f"Instrument '{normalized}' on BINANCE is not in Instrument Master. "
                "Run Binance discovery first."
            )
        return instrument

    async def _latest_candle_open_time(
        self, instrument_id: int, timeframe: str
    ) -> datetime | None:
        stmt = select(func.max(MarketCandle.open_time)).where(
            MarketCandle.instrument_id == instrument_id,
            MarketCandle.timeframe == timeframe,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def sync_historical_candles(
        self,
        *,
        symbols: list[str] | None = None,
        timeframes: list[str] | None = None,
        days: int | None = None,
        incremental: bool = True,
    ) -> dict[str, Any]:
        """Paginate, validate, and idempotently persist historical Binance klines."""
        enforce_shared_pipeline_access(
            self.policy_service,
            BINANCE_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        target_symbols = [
            s.strip().upper()
            for s in (symbols or self.settings.BINANCE_INITIAL_SYMBOLS)
            if s.strip()
        ]
        target_tfs = [
            tf.strip()
            for tf in (timeframes or self.settings.BINANCE_INITIAL_TIMEFRAMES)
            if tf.strip()
        ]
        for tf in target_tfs:
            if tf not in SUPPORTED_KLINE_INTERVALS:
                raise ValueError(f"Unsupported timeframe '{tf}'.")

        lookback_days = days or self.settings.BINANCE_HISTORICAL_DAYS
        now = datetime.now(timezone.utc)
        default_start = now - timedelta(days=lookback_days)

        total_fetched = 0
        total_inserted = 0
        errors: list[str] = []

        for sym in target_symbols:
            instrument = await self._resolve_binance_instrument(sym)
            for tf in target_tfs:
                step_ms = INTERVAL_MILLISECONDS[tf]
                start_dt = default_start
                if incremental:
                    latest = await self._latest_candle_open_time(instrument.id, tf)
                    if latest is not None and latest > start_dt:
                        # Overlap by 1 bar to close partial candles safely; deduplicated by PK
                        start_dt = latest

                cursor_dt = start_dt
                seen_open_times: set[datetime] = set()

                try:
                    while cursor_dt < now:
                        klines: list[BinanceKline] = await self.provider.fetch_klines(
                            symbol=sym,
                            interval=tf,
                            start_time=cursor_dt,
                            end_time=now,
                            limit=MAX_KLINES_PER_REQUEST,
                        )
                        if not klines:
                            break

                        batch_rows: list[dict[str, Any]] = []
                        ingested_at = datetime.now(timezone.utc)
                        for k in klines:
                            total_fetched += 1
                            if k.open_time in seen_open_times:
                                continue
                            seen_open_times.add(k.open_time)
                            batch_rows.append(
                                {
                                    "instrument_id": instrument.id,
                                    "timeframe": tf,
                                    "open_time": k.open_time,
                                    "close_time": k.close_time,
                                    "open": k.open,
                                    "high": k.high,
                                    "low": k.low,
                                    "close": k.close,
                                    "base_volume": k.base_volume,
                                    "quote_volume": k.quote_volume,
                                    "trade_count": k.trade_count,
                                    "taker_buy_base_volume": k.taker_buy_base_volume,
                                    "taker_buy_quote_volume": k.taker_buy_quote_volume,
                                    "provider_code": BINANCE_PROVIDER_CODE,
                                    "feed": "default",
                                    "exchange_code": BINANCE_EXCHANGE_CODE,
                                    "original_symbol": sym,
                                    "entitlement_tier": "public_spot",
                                    "source_type": "HISTORICAL_REST",
                                    "validation_status": "VALIDATED",
                                    "ingestion_timestamp": ingested_at,
                                    "raw_metadata": k.raw_metadata,
                                }
                            )

                        if batch_rows:
                            stmt = pg_insert(MarketCandle).values(batch_rows)
                            stmt = stmt.on_conflict_do_update(
                                index_elements=[
                                    "instrument_id",
                                    "timeframe",
                                    "open_time",
                                    "provider_code",
                                    "feed",
                                ],
                                set_={c: stmt.excluded[c] for c in _CHANGES_UNTIL_CLOSE},
                                # Finished candles never change. One saved before it closed does.
                                where=MarketCandle.ingestion_timestamp <= MarketCandle.close_time,
                            )
                            res = await self.session.execute(stmt)
                            total_inserted += int(res.rowcount or 0)

                            if self.event_publisher is not None:
                                latest_k = klines[-1]
                                evt = self.event_publisher.build_market_event(
                                    event_type=EventType.MARKET_DATA_VALIDATED,
                                    exchange_code=BINANCE_EXCHANGE_CODE,
                                    instrument_id=instrument.id,
                                    exchange_timestamp=latest_k.open_time,
                                    idempotency_key=f"candle:{instrument.id}:{tf}:{latest_k.open_time.isoformat()}",
                                    payload={
                                        "symbol": sym,
                                        "timeframe": tf,
                                        "count": len(batch_rows),
                                    },
                                )
                                await self.event_publisher.publish_event(evt)

                        last_open = klines[-1].open_time
                        next_dt = last_open + timedelta(milliseconds=step_ms)
                        if next_dt <= cursor_dt or len(klines) < MAX_KLINES_PER_REQUEST:
                            break
                        cursor_dt = next_dt
                except Exception as exc:
                    errors.append(f"{sym}/{tf}: {exc}")
                    logger.warning("Historical candle sync error for %s/%s: %s", sym, tf, exc)
                    if self.event_publisher is not None:
                        rej_evt = self.event_publisher.build_market_event(
                            event_type=EventType.MARKET_DATA_REJECTED,
                            exchange_code=BINANCE_EXCHANGE_CODE,
                            instrument_id=instrument.id,
                            exchange_timestamp=None,
                            payload={"symbol": sym, "timeframe": tf, "error": str(exc)},
                        )
                        await self.event_publisher.publish_event(rej_evt)

        await self.session.commit()
        return {
            "symbols": target_symbols,
            "timeframes": target_tfs,
            "days": lookback_days,
            "candles_fetched": total_fetched,
            "candles_inserted": total_inserted,
            "errors": errors,
        }

    async def sync_trades(
        self,
        *,
        symbol: str,
        use_agg_trades: bool = True,
        limit: int = 500,
    ) -> dict[str, Any]:
        """Fetch and idempotently store raw or aggregate Binance Spot trades."""
        enforce_shared_pipeline_access(
            self.policy_service,
            BINANCE_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        sym = symbol.strip().upper()
        instrument = await self._resolve_binance_instrument(sym)
        trades: list[BinanceTrade] = (
            await self.provider.fetch_agg_trades(symbol=sym, limit=limit)
            if use_agg_trades
            else await self.provider.fetch_recent_trades(symbol=sym, limit=limit)
        )

        ingested_at = datetime.now(timezone.utc)
        rows = [
            {
                "instrument_id": instrument.id,
                "trade_kind": t.trade_kind,
                "exchange_trade_id": t.exchange_trade_id,
                "exchange_timestamp": t.exchange_timestamp,
                "trade_price": t.trade_price,
                "trade_quantity": t.trade_quantity,
                "quote_quantity": t.quote_quantity,
                "is_buyer_maker": t.is_buyer_maker,
                "provider_code": BINANCE_PROVIDER_CODE,
                "exchange_code": BINANCE_EXCHANGE_CODE,
                "original_symbol": sym,
                "source_type": t.source_type,
                "validation_status": "VALIDATED",
                "ingestion_timestamp": ingested_at,
                "raw_metadata": t.raw_metadata,
            }
            for t in trades
        ]

        inserted = 0
        if rows:
            stmt = (
                pg_insert(MarketTrade)
                .values(rows)
                .on_conflict_do_nothing(
                    index_elements=[
                        "instrument_id",
                        "trade_kind",
                        "exchange_trade_id",
                        "exchange_timestamp",
                    ]
                )
            )
            res = await self.session.execute(stmt)
            inserted = int(res.rowcount or 0)
            await self.session.commit()

        return {
            "symbol": sym,
            "trade_kind": "AGGREGATE" if use_agg_trades else "RAW",
            "trades_fetched": len(trades),
            "trades_inserted": inserted,
        }

