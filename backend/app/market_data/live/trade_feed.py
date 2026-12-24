"""Sends live Binance and Alpaca trades to the stream the pipeline worker reads.

A feed starts only if it is switched on in the settings and its provider is approved in the
entitlement registry. Upstox is not here: it sends price updates, not individual trades.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import DataAccessPolicyService
from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.market_data.instruments.models import Exchange, Instrument

logger = logging.getLogger(__name__)

RAW_TRADE_STREAM = "ifi:stream:market.raw"
RESTART_CHECK_SECONDS = 60.0
_PURPOSES = (DataPurpose.INGESTION, DataPurpose.ANALYTICS, DataPurpose.STORAGE)


@dataclass(frozen=True)
class _Listing:
    instrument_id: int
    exchange: str
    currency: str


@dataclass
class _Feed:
    provider_code: str
    enabled: bool
    symbols: list[str]
    manager: Any
    subscribe: Callable[[list[str]], None]
    market: str
    exchanges: tuple[str, ...]
    listings: dict[str, _Listing] = field(default_factory=dict)
    state: str = "OFF"
    reason: str = ""
    published: int = 0
    failed: int = 0
    last_trade_at: datetime | None = None


class LiveTradeFeedService:
    """Starts the approved live feeds and publishes each trade once."""

    def __init__(
        self,
        *,
        settings: Settings,
        policy_service: DataAccessPolicyService,
        event_backbone: EventBackboneService,
        session_factory: async_sessionmaker[AsyncSession],
        binance_ws: Any,
        alpaca_ws: Any,
    ) -> None:
        self.policy = policy_service
        self.backbone = event_backbone
        self.session_factory = session_factory
        self._quotes: dict[str, dict[str, Any]] = {}
        self._watch_task: asyncio.Task[None] | None = None
        self.feeds = {
            "BINANCE": _Feed(
                provider_code="BINANCE",
                enabled=settings.BINANCE_ENABLED,
                symbols=[s.strip().upper() for s in settings.BINANCE_INITIAL_SYMBOLS],
                manager=binance_ws,
                subscribe=lambda symbols: binance_ws.set_subscriptions(
                    binance_ws.build_stream_names(symbols, include_book_ticker=False)
                ),
                market="CRYPTO",
                exchanges=("BINANCE",),
            ),
            "ALPACA": _Feed(
                provider_code="ALPACA",
                enabled=settings.ALPACA_ENABLED,
                symbols=[s.strip().upper() for s in settings.ALPACA_WATCHLIST][
                    : settings.ALPACA_MAX_WS_SYMBOLS
                ],
                manager=alpaca_ws,
                # Quotes show whether the buyer or the seller started a trade.
                subscribe=lambda symbols: alpaca_ws.set_subscriptions(trades=symbols, quotes=symbols),
                market="UNITED_STATES",
                exchanges=("NASDAQ", "NYSE"),
            ),
        }
        binance_ws.on_message = self.on_binance_message
        alpaca_ws.on_message = self.on_alpaca_message

    def _blocked_reason(self, feed: _Feed) -> str | None:
        for purpose in _PURPOSES:
            decision = self.policy.check_access(
                feed.provider_code, purpose, DataAccessScope.TEAM, record_metrics=False
            )
            if not decision.allowed:
                return decision.human_readable_reason
        return None

    async def start(self) -> None:
        """Start every feed that is switched on and approved."""
        for feed in self.feeds.values():
            await self._start_feed(feed)
        if any(f.state == "RUNNING" for f in self.feeds.values()):
            self._watch_task = asyncio.create_task(self._watch(), name="live-trade-feed-watch")

    async def _start_feed(self, feed: _Feed) -> None:
        if not feed.enabled:
            feed.state, feed.reason = "OFF", f"{feed.provider_code}_ENABLED is false."
            return
        blocked = self._blocked_reason(feed)
        if blocked is not None:
            feed.state, feed.reason = "BLOCKED", blocked
            logger.warning("Live %s trades are blocked: %s", feed.provider_code, blocked)
            return
        if not feed.symbols:
            feed.state, feed.reason = "OFF", "No symbols are configured."
            return
        try:
            feed.listings = await self._load_listings(feed)
            feed.subscribe(feed.symbols)
            await feed.manager.start()
        except Exception as exc:
            feed.state, feed.reason = "ERROR", str(exc)
            logger.warning("Live %s trades did not start: %s", feed.provider_code, exc)
            return
        feed.state, feed.reason = "RUNNING", ""
        logger.info("Live %s trades started for %d symbols", feed.provider_code, len(feed.symbols))

    async def _load_listings(self, feed: _Feed) -> dict[str, _Listing]:
        async with self.session_factory() as session:
            rows = await session.execute(
                select(Instrument.symbol, Instrument.id, Exchange.exchange_code, Instrument.currency)
                .join(Exchange, Instrument.exchange_id == Exchange.id)
                .where(Exchange.exchange_code.in_(feed.exchanges), Instrument.symbol.in_(feed.symbols))
            )
            return {symbol: _Listing(iid, exchange, currency) for symbol, iid, exchange, currency in rows}

    async def _watch(self) -> None:
        """The connections give up after several failed tries, so start them again."""
        while True:
            await asyncio.sleep(RESTART_CHECK_SECONDS)
            for feed in self.feeds.values():
                if feed.state not in ("RUNNING", "ERROR"):
                    continue
                if self._blocked_reason(feed) is not None:
                    await feed.manager.stop()  # Approval was withdrawn while running.
                    await self._start_feed(feed)
                elif not feed.manager.status()["running"]:
                    await feed.manager.stop()
                    await self._start_feed(feed)

    async def stop(self) -> None:
        if self._watch_task is not None:
            self._watch_task.cancel()
            await asyncio.gather(self._watch_task, return_exceptions=True)
            self._watch_task = None
        for feed in self.feeds.values():
            await feed.manager.stop()

    async def on_binance_message(self, message: dict[str, Any]) -> None:
        t = message.get("data", message)
        if t.get("e") != "trade":
            return
        await self._publish(
            self.feeds["BINANCE"],
            symbol=t["s"],
            price=t["p"],
            quantity=t["q"],
            trade_id=str(t["t"]),
            timestamp=datetime.fromtimestamp(t["T"] / 1000, tz=timezone.utc),
            extra={"is_buyer_maker": bool(t["m"])},
        )

    async def on_alpaca_message(self, message: dict[str, Any]) -> None:
        symbol = message.get("S")
        if message.get("T") == "q":
            self._quotes[symbol] = message
            return
        if message.get("T") != "t":
            return
        timestamp = datetime.fromisoformat(message["t"])
        extra: dict[str, Any] = {"feed_mode": "iex"}
        quote = self._quotes.get(symbol)
        if quote and quote.get("bp") and quote.get("ap"):
            quoted_at = datetime.fromisoformat(quote["t"])
            if quoted_at <= timestamp:
                extra.update(
                    bid_price_at_trade=str(quote["bp"]),
                    ask_price_at_trade=str(quote["ap"]),
                    quote_timestamp=quoted_at.isoformat(),
                )
        await self._publish(
            self.feeds["ALPACA"],
            symbol=symbol,
            price=message["p"],
            quantity=message["s"],
            trade_id=f"{message.get('x', '')}-{message['i']}",
            timestamp=timestamp,
            extra=extra,
        )

    async def _publish(
        self,
        feed: _Feed,
        *,
        symbol: str,
        price: Any,
        quantity: Any,
        trade_id: str,
        timestamp: datetime,
        extra: dict[str, Any],
    ) -> None:
        listing = feed.listings.get(symbol)
        record = self.policy.registry.get(feed.provider_code)
        exchange = listing.exchange if listing else feed.exchanges[0]
        currency = listing.currency if listing else ("USDT" if feed.market == "CRYPTO" else "USD")
        envelope = StandardEventEnvelope(
            event_type="market.trade",
            occurred_at=timestamp,
            producer=feed.provider_code,
            provider_code=feed.provider_code,
            market=feed.market,
            instrument_id=listing.instrument_id if listing else None,
            data_classification=record.data_classification,
            access_scope=DataAccessScope.TEAM,
            # The same trade sent again after a reconnect is recognized as a repeat.
            idempotency_key=f"{feed.provider_code}:{symbol}:{timestamp.date()}:{trade_id}",
            payload={
                "exchange": exchange,
                "instrument": symbol,
                "trade_price": str(price),
                "trade_quantity": str(quantity),
                "exchange_trade_id": trade_id,
                "currency": currency,
                "source_timestamp": timestamp.isoformat(),
                "received_timestamp": datetime.now(timezone.utc).isoformat(),
                "entitlement_reference": record.authorization_reference,
                **extra,
            },
        )
        try:
            await self.backbone.publish(stream_name=RAW_TRADE_STREAM, envelope=envelope)
        except Exception as exc:
            feed.failed += 1
            if feed.failed == 1 or feed.failed % 1000 == 0:
                logger.error("%d live %s trades were not published: %s", feed.failed, feed.provider_code, exc)
            return
        feed.published += 1
        feed.last_trade_at = timestamp

    def status(self) -> list[dict[str, Any]]:
        return [
            {
                "provider_code": f.provider_code,
                "state": f.state,
                "reason": f.reason,
                "symbols": f.symbols,
                "connected": bool(f.manager.status()["connected"]),
                "trades_published": f.published,
                "trades_failed": f.failed,
                "last_trade_at": f.last_trade_at.isoformat() if f.last_trade_at else None,
            }
            for f in self.feeds.values()
        ]
