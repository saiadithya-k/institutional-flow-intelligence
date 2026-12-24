"""Prices for simulated orders, taken only from market data the server saved itself."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import DataAccessPolicyService
from app.market_data.aggregation.models import MarketSectorClassification
from app.market_data.flow.models import TradeFlowObservation
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.personal.models import PersonalMarketQuote
from app.market_data.scheduler.calendars import MarketCalendarResolver
from app.market_data.timeseries.models import MarketCandle, MarketQuote, MarketTrade
from app.risk.enums import OrderSide

# Users can loosen their own staleness limit, so this one is fixed.
MAX_PRICE_AGE = timedelta(minutes=15)
# Provider clocks can run slightly ahead of ours.
MAX_CLOCK_SKEW = timedelta(seconds=5)
SPOT_ASSET_CLASSES = ("EQUITY", "ETF", "CRYPTO_SPOT", "CRYPTO")


@dataclass(frozen=True)
class ServerPrice:
    """A saved market price, with the instrument facts an order needs."""

    price: Decimal
    timestamp: datetime
    provider_code: str
    access_scope: DataAccessScope
    symbol: str
    exchange: str
    currency: str
    instrument_id: int | None = None
    sector: str | None = None
    is_session_open: bool = True
    is_eligible: bool = True


class PaperPriceService:
    """Finds the newest saved price that may be used for paper trading."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        calendar: MarketCalendarResolver | None = None,
    ) -> None:
        self.policy_service = policy_service
        self.calendar = calendar or MarketCalendarResolver()

    async def get_price(
        self,
        *,
        symbol: str,
        exchange: str,
        side: OrderSide,
        session: AsyncSession,
        now: datetime | None = None,
    ) -> ServerPrice:
        """Return the price for an order, or raise if the server has no recent one."""
        current = now or datetime.now(timezone.utc)
        instrument, venue = await self._find_instrument(symbol, exchange, session)
        found = await self._recent_prices(instrument.id, side, session, current)
        if not found:
            raise IFIException(
                status_code=409,
                error_code="NO_MARKET_PRICE",
                message=(
                    f"The server has no recent market price for {instrument.symbol} on "
                    f"{venue.exchange_code}, so the order cannot be simulated."
                ),
            )
        # If no provider is allowed, the risk check refuses the newest price and says why.
        price, timestamp, provider, scope = next((f for f in found if self._allowed(f[2], f[3])), found[0])
        is_open, _reason = self.calendar.is_session_tradable(
            market=venue.market, exchange=venue.exchange_code, timestamp_utc=current
        )
        return ServerPrice(
            price=price.quantize(Decimal("0.000001")),
            timestamp=timestamp,
            provider_code=provider,
            access_scope=scope,
            symbol=instrument.symbol,
            exchange=venue.exchange_code,
            currency=instrument.currency.upper(),
            instrument_id=instrument.id,
            sector=await self._sector(instrument.id, session, current),
            is_session_open=is_open,
            is_eligible=instrument.status == "ACTIVE" and venue.is_active,
        )

    def is_allowed(self, price: ServerPrice) -> bool:
        """Whether the price's provider may still be used for paper trading."""
        return self._allowed(price.provider_code, price.access_scope)

    def _allowed(self, provider: str, scope: DataAccessScope) -> bool:
        return self.policy_service is None or self.policy_service.check_access(
            provider, DataPurpose.PAPER_TRADING, scope, record_metrics=False
        ).allowed

    @staticmethod
    async def _find_instrument(
        symbol: str, exchange: str, session: AsyncSession
    ) -> tuple[Instrument, Exchange]:
        rows = (
            await session.execute(
                select(Instrument, Exchange)
                .join(Exchange, Instrument.exchange_id == Exchange.id)
                .where(
                    Exchange.exchange_code == exchange.strip().upper(),
                    Instrument.symbol == symbol.strip().upper(),
                    Instrument.asset_class.in_(SPOT_ASSET_CLASSES),
                )
            )
        ).all()
        if len(rows) != 1:
            raise IFIException(
                status_code=404,
                error_code="INSTRUMENT_NOT_FOUND",
                message=f"{symbol.strip().upper()} on {exchange.strip().upper()} is not a known stock or coin.",
            )
        return rows[0][0], rows[0][1]

    @staticmethod
    async def _recent_prices(
        instrument_id: int, side: OrderSide, session: AsyncSession, now: datetime
    ) -> list[tuple[Decimal, datetime, str, DataAccessScope]]:
        """Return the newest price of each provider and kind of data, newest first."""
        # A buyer pays the asking price and a seller gets the bid.
        quote_price = MarketQuote.ask_price if side == OrderSide.BUY else MarketQuote.bid_price
        team, personal = DataAccessScope.TEAM, DataAccessScope.PERSONAL
        sources = (
            (MarketQuote, quote_price, MarketQuote.source_timestamp, team, MarketQuote.validation_status == "VALIDATED"),
            (MarketTrade, MarketTrade.trade_price, MarketTrade.exchange_timestamp, team, MarketTrade.validation_status == "VALIDATED"),
            (  # Live trades that passed the pipeline's quality check.
                TradeFlowObservation,
                TradeFlowObservation.trade_price,
                TradeFlowObservation.source_timestamp,
                team,
                TradeFlowObservation.validation_status.in_(("ACCEPTED", "ACCEPTED_WITH_WARNINGS")),
            ),
            (
                MarketCandle,
                MarketCandle.close,
                MarketCandle.close_time,
                team,
                (MarketCandle.validation_status == "VALIDATED") & (MarketCandle.timeframe == "1m"),
            ),
            (PersonalMarketQuote, PersonalMarketQuote.ltp, PersonalMarketQuote.source_timestamp_utc, personal, PersonalMarketQuote.ltp.is_not(None)),
        )
        found: list[tuple[Decimal, datetime, str, DataAccessScope]] = []
        for model, price, timestamp, scope, usable in sources:
            # A candle's close is a real price only once the candle has closed.
            latest = now if model is MarketCandle else now + MAX_CLOCK_SKEW
            rows = await session.execute(
                select(price, timestamp, model.provider_code)
                .where(
                    model.instrument_id == instrument_id,
                    usable,
                    price > 0,
                    timestamp >= now - MAX_PRICE_AGE,
                    timestamp <= latest,
                )
                .distinct(model.provider_code)
                .order_by(model.provider_code, timestamp.desc())
            )
            found.extend((p, ts, provider, scope) for p, ts, provider in rows)
        return sorted(found, key=lambda f: f[1], reverse=True)

    @staticmethod
    async def _sector(instrument_id: int, session: AsyncSession, now: datetime) -> str | None:
        c = MarketSectorClassification
        return await session.scalar(
            select(c.sector_id)
            .where(
                c.instrument_id == instrument_id,
                c.is_active.is_(True),
                c.effective_from <= now,
                or_(c.effective_to.is_(None), c.effective_to > now),
            )
            .order_by(c.effective_from.desc())
            .limit(1)
        )
