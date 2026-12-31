"""Loads stored candles and flow scores for research."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backtesting.schemas import HistoricalCandleInput
from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import DataAccessPolicyService
from app.market_data.flow_scoring.models import MarketFlowStrengthScore
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.timeseries.models import MarketCandle

TIMEFRAMES = {
    "5m": timedelta(minutes=5), "15m": timedelta(minutes=15), "1h": timedelta(hours=1),
    "4h": timedelta(hours=4), "1d": timedelta(days=1),
}
MIN_BARS = 120
MAX_BARS = 5000


@dataclass
class ResearchData:
    symbol: str
    exchange: str
    market: str
    timeframe: str
    provider_code: str
    candles: list[HistoricalCandleInput]
    taker_buy_share: list[float | None]
    scores: list[MarketFlowStrengthScore]
    missing_bars_pct: float
    is_synthetic: bool

    @property
    def bars_per_year(self) -> int:
        """Bars in a year of trading, for yearly figures. Coins trade all day, stocks about 6.5 hours."""
        hours = TIMEFRAMES[self.timeframe].total_seconds() / 3600
        if self.market == "CRYPTO":
            return round(365 * 24 / hours)
        return 252 if hours >= 24 else round(252 * 6.5 / hours)


async def load_research_data(
    *, exchange: str, symbol: str, timeframe: str, bars: int, is_owner: bool,
    policy: DataAccessPolicyService | None, session: AsyncSession, now: datetime | None = None,
) -> ResearchData:
    if timeframe not in TIMEFRAMES:
        raise IFIException(status_code=422, error_code="UNKNOWN_TIMEFRAME", message=f"Use one of {', '.join(TIMEFRAMES)}.")
    at = now or datetime.now(timezone.utc)
    row = (
        await session.execute(
            select(Instrument, Exchange)
            .join(Exchange, Instrument.exchange_id == Exchange.id)
            .where(Exchange.exchange_code == exchange.strip().upper(), Instrument.symbol == symbol.strip().upper())
            .order_by(Instrument.id)
            .limit(1)
        )
    ).first()
    if row is None:
        raise IFIException(
            status_code=404, error_code="INSTRUMENT_NOT_FOUND",
            message=f"{symbol.strip().upper()} on {exchange.strip().upper()} is not in the instrument list.",
        )
    instrument, venue = row
    counts = (
        await session.execute(
            select(MarketCandle.provider_code, MarketCandle.feed, func.count())
            .where(
                MarketCandle.instrument_id == instrument.id, MarketCandle.timeframe == timeframe,
                MarketCandle.close_time <= at,
            )
            .group_by(MarketCandle.provider_code, MarketCandle.feed)
            .order_by(func.count().desc())
        )
    ).all()
    refused = None
    for provider, feed, count in counts:
        refused = _refusal(policy, provider, is_owner=is_owner)
        if refused is None:
            break
    else:
        if refused is not None:
            raise IFIException(status_code=403, error_code="DATA_NOT_PERMITTED", message=refused)
        count = 0
    if count < MIN_BARS:
        raise IFIException(
            status_code=409, error_code="NOT_ENOUGH_HISTORY",
            message=(
                f"{instrument.symbol} has {count} stored {timeframe} candles. At least {MIN_BARS} are needed for a "
                "meaningful test."
            ),
        )
    rows = list(
        await session.scalars(
            select(MarketCandle)
            .where(
                MarketCandle.instrument_id == instrument.id, MarketCandle.timeframe == timeframe,
                MarketCandle.provider_code == provider, MarketCandle.feed == feed, MarketCandle.close_time <= at,
            )
            .order_by(MarketCandle.open_time.desc())
            .limit(min(bars, MAX_BARS))
        )
    )[::-1]
    synthetic = any("SYNTHETIC" in f"{c.source_type} {c.entitlement_tier}".upper() for c in rows)
    candles = [
        HistoricalCandleInput(
            symbol=instrument.symbol, open_time=c.open_time, close_time=c.close_time, open=c.open, high=c.high,
            low=c.low, close=c.close, volume=c.base_volume, provider_code=c.provider_code, is_synthetic=synthetic,
        )
        for c in rows
    ]
    share = [
        float(c.taker_buy_base_volume / c.base_volume) if c.taker_buy_base_volume is not None and c.base_volume else None
        for c in rows
    ]
    scores = list(
        await session.scalars(
            select(MarketFlowStrengthScore)
            .where(
                MarketFlowStrengthScore.instrument_id == instrument.id,
                MarketFlowStrengthScore.timeframe == timeframe,
                MarketFlowStrengthScore.window_end >= rows[0].open_time,
                MarketFlowStrengthScore.window_end <= at,
                MarketFlowStrengthScore.score_status == "READY",
            )
            .order_by(MarketFlowStrengthScore.window_end)
        )
    )
    missing = 0.0
    if venue.market == "CRYPTO":  # Stock markets close, so their gaps are normal.
        expected = (rows[-1].open_time - rows[0].open_time) / TIMEFRAMES[timeframe] + 1
        missing = max(0.0, 100 * (1 - len(rows) / expected))
    return ResearchData(
        symbol=instrument.symbol, exchange=venue.exchange_code, market=str(venue.market), timeframe=timeframe,
        provider_code=provider, candles=candles, taker_buy_share=share, scores=scores,
        missing_bars_pct=round(missing, 2), is_synthetic=synthetic,
    )


def _refusal(policy: DataAccessPolicyService | None, provider: str, *, is_owner: bool) -> str | None:
    if policy is None:
        return "The data policy is not available."
    decision = policy.check_access(provider, DataPurpose.BACKTESTING, DataAccessScope.TEAM, record_metrics=False)
    if not decision.allowed:
        return decision.human_readable_reason
    record = policy.registry.get(provider)
    if not is_owner and not (record.allowed_team_display or record.allowed_derived_team_display):
        return f"{provider} data is for the owner's personal use only."
    return None


async def list_coverage(
    *, is_owner: bool, policy: DataAccessPolicyService | None, session: AsyncSession
) -> list[dict[str, object]]:
    """Which stored histories are long enough to test and may be used by this user."""
    rows = await session.execute(
        select(
            Exchange.exchange_code, Instrument.symbol, MarketCandle.timeframe, MarketCandle.provider_code,
            func.count(), func.min(MarketCandle.open_time), func.max(MarketCandle.close_time),
        )
        .join(Instrument, Instrument.id == MarketCandle.instrument_id)
        .join(Exchange, Exchange.id == Instrument.exchange_id)
        .where(MarketCandle.timeframe.in_(TIMEFRAMES))
        .group_by(Exchange.exchange_code, Instrument.symbol, MarketCandle.timeframe, MarketCandle.provider_code)
        .having(func.count() >= MIN_BARS)
        .order_by(Instrument.symbol, MarketCandle.timeframe)
        .limit(500)
    )
    return [
        {
            "exchange": ex, "symbol": sym, "timeframe": tf, "provider": prov, "bars": n,
            "from": first.isoformat(), "to": last.isoformat(),
        }
        for ex, sym, tf, prov, n, first, last in rows
        if _refusal(policy, prov, is_owner=is_owner) is None
    ]
