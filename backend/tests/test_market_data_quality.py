"""Comprehensive deterministic tests for M2.2.8 Market Data Validation & Quality Engine."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import math
import os
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.entitlements.enums import AuthorizationStatus, DataAccessScope, DataPurpose
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.entitlements.registry import (
    ProviderEntitlementRegistry,
    seed_default_entitlements,
)
from app.main import create_app
from app.market_data.domain.enums import AssetClass, Market
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.personal.models import (
    PersonalDepthSnapshot,
    PersonalMarketQuote,
)
from app.market_data.providers.upstox.ingestion import UpstoxPersonalIngestionService
from app.market_data.providers.upstox.provider import UpstoxProvider
from app.market_data.providers.upstox.schemas import UpstoxDepthLevel, UpstoxFeedTick
from app.market_data.quality import (
    CandleValidator,
    DuplicateDetector,
    GapClassification,
    IndianMarketSessionValidator,
    MarketDataQualityEngine,
    MarketSessionState,
    NormalizedCandleObservation,
    NormalizedDepthLevel,
    NormalizedQuoteObservation,
    QualityReasonCode,
    SpecialSession,
    ValidationOutcome,
    validate_market_depth,
)
from app.market_data.quality.models import (
    PersonalMarketDataQuality,
    PersonalMarketDataRejection,
)
from app.market_data.timeseries.models import MarketCandle, MarketQuote, MarketTrade

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)

# Wednesday 2026-12-09 05:00 UTC = 10:30 IST (NSE/BSE normal open)
OPEN_UTC = datetime(2026, 12, 9, 5, 0, tzinfo=timezone.utc)
# Saturday 2026-12-12 05:00 UTC = 10:30 IST (weekend closed)
CLOSED_UTC = datetime(2026, 12, 12, 5, 0, tzinfo=timezone.utc)


def _quote(**overrides) -> NormalizedQuoteObservation:
    base = dict(
        provider_code="UPSTOX",
        instrument_id=1,
        provider_instrument_key="NSE_EQ|INE002A01018",
        exchange_code="NSE",
        segment="NSE_EQ",
        feed_mode="ltpc",
        ltp=1285.5,
        ltq=10,
        volume_traded_today=10000,
        source_timestamp_utc=OPEN_UTC,
        received_timestamp=OPEN_UTC + timedelta(milliseconds=100),
    )
    base.update(overrides)
    return NormalizedQuoteObservation(**base)


def _candle(**overrides) -> NormalizedCandleObservation:
    base = dict(
        provider_code="UPSTOX",
        instrument_id=1,
        provider_instrument_key="NSE_EQ|INE002A01018",
        exchange_code="NSE",
        segment="NSE_EQ",
        timeframe="5m",
        open_time_utc=datetime(2026, 12, 9, 5, 0, tzinfo=timezone.utc),
        open=100.0,
        high=105.0,
        low=99.0,
        close=103.0,
        volume=500,
    )
    base.update(overrides)
    return NormalizedCandleObservation(**base)


# --- 1-10: Quote validation ---


def test_quote_validation_cases() -> None:
    engine = MarketDataQualityEngine()

    # 1. Valid quote
    r_valid = engine.validate_quote(_quote())
    assert r_valid.outcome == ValidationOutcome.ACCEPTED
    assert r_valid.quality_score >= 95.0

    # 2. Negative price
    r_neg = engine.validate_quote(_quote(ltp=-10.0))
    assert r_neg.outcome == ValidationOutcome.REJECTED
    assert QualityReasonCode.INVALID_PRICE in r_neg.reason_codes

    # 3. NaN price
    r_nan = engine.validate_quote(_quote(ltp=math.nan))
    assert r_nan.outcome == ValidationOutcome.REJECTED
    assert QualityReasonCode.NON_FINITE_PRICE in r_nan.reason_codes

    # 4. Infinite price
    r_inf = engine.validate_quote(_quote(ltp=math.inf))
    assert r_inf.outcome == ValidationOutcome.REJECTED
    assert QualityReasonCode.NON_FINITE_PRICE in r_inf.reason_codes

    # 5. Negative quantity
    r_neg_q = engine.validate_quote(_quote(ltq=-5))
    assert r_neg_q.outcome == ValidationOutcome.REJECTED
    assert QualityReasonCode.NEGATIVE_QUANTITY in r_neg_q.reason_codes

    # 6. Invalid (missing) source timestamp
    r_no_ts = engine.validate_quote(_quote(source_timestamp_utc=None))
    assert r_no_ts.outcome == ValidationOutcome.REJECTED
    assert QualityReasonCode.MISSING_SOURCE_TIMESTAMP in r_no_ts.reason_codes

    # 7. Future timestamp
    r_fut = engine.validate_quote(
        _quote(source_timestamp_utc=OPEN_UTC + timedelta(minutes=2), received_timestamp=OPEN_UTC)
    )
    assert r_fut.outcome == ValidationOutcome.REJECTED
    assert QualityReasonCode.FUTURE_TIMESTAMP in r_fut.reason_codes

    # 8. Bid greater than ask (crossed quote classified, not auto-rejected)
    r_crossed = engine.validate_quote(
        _quote(bid_price=101.0, ask_price=100.0, ltp=100.5, sequence_id=2)
    )
    assert r_crossed.outcome == ValidationOutcome.ACCEPTED_WITH_WARNINGS
    assert QualityReasonCode.CROSSED_MARKET in r_crossed.reason_codes

    # 9. Locked market (bid == ask)
    r_locked = engine.validate_quote(
        _quote(bid_price=100.0, ask_price=100.0, ltp=100.0, sequence_id=3, source_timestamp_utc=OPEN_UTC + timedelta(seconds=1), received_timestamp=OPEN_UTC + timedelta(seconds=1))
    )
    assert r_locked.outcome == ValidationOutcome.ACCEPTED_WITH_WARNINGS
    assert QualityReasonCode.LOCKED_MARKET in r_locked.reason_codes

    # 10. Missing optional fields (no depth, no bid/ask, valid LTPC)
    r_opt = engine.validate_quote(
        _quote(ltp=1290.0, ltq=None, bid_price=None, ask_price=None, source_timestamp_utc=OPEN_UTC + timedelta(seconds=2), received_timestamp=OPEN_UTC + timedelta(seconds=2))
    )
    assert r_opt.outcome == ValidationOutcome.ACCEPTED


# --- 11-18: Market depth ---


def test_market_depth_validation_cases() -> None:
    # 11. Valid 5-level depth
    d5 = [NormalizedDepthLevel(bid_price=100 - i, bid_quantity=10, ask_price=101 + i, ask_quantity=10) for i in range(5)]
    assert validate_market_depth(d5, feed_mode="full").hard_failure is False

    # 12. Valid 30-level depth
    d30 = [NormalizedDepthLevel(bid_price=100 - i * 0.1, bid_quantity=10, ask_price=101 + i * 0.1, ask_quantity=10) for i in range(30)]
    assert validate_market_depth(d30, feed_mode="full_d30").hard_failure is False

    # 13. Invalid price ordering
    bad_ord = [
        NormalizedDepthLevel(bid_price=99, bid_quantity=10, ask_price=101, ask_quantity=10),
        NormalizedDepthLevel(bid_price=100, bid_quantity=10, ask_price=102, ask_quantity=10),
    ]
    r_ord = validate_market_depth(bad_ord, feed_mode="full")
    assert r_ord.hard_failure is True
    assert QualityReasonCode.INVALID_DEPTH_ORDERING in r_ord.reason_codes

    # 14. Negative depth quantity
    neg_q = [NormalizedDepthLevel(bid_price=100, bid_quantity=-1, ask_price=101, ask_quantity=10)]
    r_nq = validate_market_depth(neg_q, feed_mode="full")
    assert r_nq.hard_failure is True
    assert QualityReasonCode.NEGATIVE_DEPTH_QUANTITY in r_nq.reason_codes

    # 15. Duplicate depth levels
    dup_lvl = [
        NormalizedDepthLevel(bid_price=100, bid_quantity=10, ask_price=101, ask_quantity=10),
        NormalizedDepthLevel(bid_price=100, bid_quantity=20, ask_price=102, ask_quantity=10),
    ]
    r_dup = validate_market_depth(dup_lvl, feed_mode="full")
    assert QualityReasonCode.DUPLICATE_DEPTH_LEVEL in r_dup.reason_codes

    # 16. Empty depth
    r_emp = validate_market_depth([], feed_mode="full")
    assert r_emp.hard_failure is False
    assert QualityReasonCode.EMPTY_DEPTH in r_emp.reason_codes

    # 17. Crossed market
    crossed = [NormalizedDepthLevel(bid_price=102, bid_quantity=10, ask_price=101, ask_quantity=10)]
    r_cr = validate_market_depth(crossed, feed_mode="full")
    assert r_cr.hard_failure is False
    assert QualityReasonCode.CROSSED_MARKET in r_cr.reason_codes

    # 18. Partial depth (2 levels in full mode)
    partial = [NormalizedDepthLevel(bid_price=100 - i, bid_quantity=5, ask_price=101 + i, ask_quantity=5) for i in range(2)]
    assert validate_market_depth(partial, feed_mode="full").hard_failure is False


# --- 19-24: Event integrity ---


def test_event_integrity_duplicate_sequence_and_bounded_cache() -> None:
    engine = MarketDataQualityEngine(
        duplicate_detector=DuplicateDetector(max_entries=3, retention_seconds=60)
    )
    # 19. Duplicate event
    q1 = _quote(sequence_id=1)
    assert engine.validate_quote(q1).outcome == ValidationOutcome.ACCEPTED
    q1_dup = _quote(sequence_id=1)
    assert engine.validate_quote(q1_dup).outcome == ValidationOutcome.DUPLICATE

    # 20. Legitimate same-timestamp different event (different ltp & sequence_id)
    q_same_ts_diff = _quote(ltp=1286.0, sequence_id=2)
    assert engine.validate_quote(q_same_ts_diff).outcome == ValidationOutcome.ACCEPTED

    # 21. Out-of-order event
    q_ooo = _quote(
        ltp=1284.0,
        sequence_id=1,
        source_timestamp_utc=OPEN_UTC - timedelta(seconds=5),
        received_timestamp=OPEN_UTC + timedelta(seconds=1),
    )
    assert engine.validate_quote(q_ooo).outcome == ValidationOutcome.OUT_OF_ORDER

    # 22. Sequence gap
    q_gap = _quote(
        ltp=1288.0,
        sequence_id=5,
        source_timestamp_utc=OPEN_UTC + timedelta(seconds=2),
        received_timestamp=OPEN_UTC + timedelta(seconds=2),
    )
    r_gap = engine.validate_quote(q_gap)
    assert r_gap.outcome == ValidationOutcome.ACCEPTED_WITH_WARNINGS
    assert QualityReasonCode.SEQUENCE_GAP in r_gap.reason_codes

    # 23. Replayed event after reconnect
    q_replay = _quote(
        ltp=1287.0,
        sequence_id=4,
        source_timestamp_utc=OPEN_UTC + timedelta(seconds=1),
        received_timestamp=OPEN_UTC + timedelta(seconds=3),
    )
    r_rep = engine.validate_quote(q_replay, is_reconnect_snapshot=True)
    assert r_rep.outcome == ValidationOutcome.OUT_OF_ORDER
    assert QualityReasonCode.REPLAYED_EVENT in r_rep.reason_codes

    # 24. Bounded duplicate cache
    assert len(engine.duplicate_detector) <= 3


# --- 25-30: Feed health ---


def test_feed_health_staleness_heartbeat_and_reconnect() -> None:
    engine = MarketDataQualityEngine()
    engine.staleness_monitor.record_connection(now=OPEN_UTC)

    # 25. Stale feed (source 120s old while market open)
    r_stale = engine.validate_quote(
        _quote(
            source_timestamp_utc=OPEN_UTC - timedelta(seconds=120),
            received_timestamp=OPEN_UTC,
        )
    )
    assert r_stale.outcome == ValidationOutcome.STALE
    assert QualityReasonCode.STALE_FEED in r_stale.reason_codes

    # 26. Missing heartbeat
    r_hb = engine.validate_quote(
        _quote(
            ltp=1291.0,
            sequence_id=10,
            source_timestamp_utc=OPEN_UTC + timedelta(seconds=60),
            received_timestamp=OPEN_UTC + timedelta(seconds=60),
        )
    )
    assert QualityReasonCode.MISSING_HEARTBEAT in r_hb.reason_codes

    # 27. Market closed (not stale even with 120s gap)
    r_closed = engine.validate_quote(
        _quote(
            provider_instrument_key="NSE_EQ|CLOSED_SYM",
            ltp=1292.0,
            sequence_id=11,
            source_timestamp_utc=CLOSED_UTC,
            received_timestamp=CLOSED_UTC + timedelta(seconds=120),
        )
    )
    assert QualityReasonCode.STALE_FEED not in r_closed.reason_codes
    assert QualityReasonCode.MARKET_CLOSED in r_closed.reason_codes

    # 28. Low-activity instrument (120s < 300s low_activity_stale_seconds -> not STALE)
    engine.staleness_monitor.record_heartbeat(OPEN_UTC + timedelta(seconds=120))
    r_low = engine.validate_quote(
        _quote(
            provider_instrument_key="NSE_EQ|LOW_ACT",
            ltp=50.0,
            is_low_activity=True,
            source_timestamp_utc=OPEN_UTC,
            received_timestamp=OPEN_UTC + timedelta(seconds=120),
        )
    )
    assert r_low.outcome != ValidationOutcome.STALE

    # 29 & 30. Disconnected WebSocket -> REJECTED/STALE -> Reconnection recovery
    engine.staleness_monitor.record_disconnection()
    r_disc = engine.validate_quote(
        _quote(
            ltp=1293.0,
            sequence_id=12,
            source_timestamp_utc=OPEN_UTC + timedelta(seconds=130),
            received_timestamp=OPEN_UTC + timedelta(seconds=130),
        )
    )
    assert QualityReasonCode.FEED_DISCONNECTED in r_disc.reason_codes

    engine.staleness_monitor.record_connection(reconnected=True, now=OPEN_UTC + timedelta(seconds=135))
    r_rec = engine.validate_quote(
        _quote(
            ltp=1294.0,
            sequence_id=13,
            source_timestamp_utc=OPEN_UTC + timedelta(seconds=135),
            received_timestamp=OPEN_UTC + timedelta(seconds=135),
        )
    )
    assert r_rec.outcome == ValidationOutcome.ACCEPTED


# --- 31-38: Candles ---


def test_candle_validation_and_gap_classification() -> None:
    engine = MarketDataQualityEngine()
    # 31. Valid OHLCV
    assert engine.validate_candle(_candle()).outcome == ValidationOutcome.ACCEPTED
    # 32. Invalid high/low
    assert engine.validate_candle(_candle(high=90.0, low=95.0)).outcome == ValidationOutcome.REJECTED
    # 33. Negative volume
    assert engine.validate_candle(_candle(volume=-1)).outcome == ValidationOutcome.REJECTED
    # 34. Duplicate candle
    assert engine.validate_candle(_candle()).outcome == ValidationOutcome.DUPLICATE
    # 35. Misaligned timestamp
    r_mis = engine.validate_candle(
        _candle(open_time_utc=datetime(2026, 12, 9, 5, 2, tzinfo=timezone.utc))
    )
    assert r_mis.outcome == ValidationOutcome.REJECTED
    assert QualityReasonCode.MISALIGNED_CANDLE_TIMESTAMP in r_mis.reason_codes

    # 36, 37, 38: Missing interval, holiday gap, no-trade interval
    sv = IndianMarketSessionValidator()
    sv.register_verified_year(2026, {date(2026, 12, 10): "Test Holiday"}, exchange_code="NSE")
    gaps_missing = CandleValidator.detect_gaps(
        [
            _candle(open_time_utc=datetime(2026, 12, 9, 5, 0, tzinfo=timezone.utc), volume=100),
            _candle(open_time_utc=datetime(2026, 12, 9, 5, 10, tzinfo=timezone.utc), volume=100),
        ],
        session_validator=sv,
    )
    assert gaps_missing[0].classification == GapClassification.MISSING_OBSERVATION

    gaps_no_trade = CandleValidator.detect_gaps(
        [
            _candle(open_time_utc=datetime(2026, 12, 9, 5, 0, tzinfo=timezone.utc), volume=0),
            _candle(open_time_utc=datetime(2026, 12, 9, 5, 10, tzinfo=timezone.utc), volume=100),
        ],
        session_validator=sv,
    )
    assert gaps_no_trade[0].classification == GapClassification.NO_TRADE_INTERVAL

    gaps_holiday = CandleValidator.detect_gaps(
        [
            _candle(timeframe="1d", open_time_utc=datetime(2026, 12, 9, 5, 0, tzinfo=timezone.utc)),
            _candle(timeframe="1d", open_time_utc=datetime(2026, 12, 11, 5, 0, tzinfo=timezone.utc)),
        ],
        session_validator=sv,
    )
    assert gaps_holiday[0].classification == GapClassification.MARKET_HOLIDAY


# --- 39-44: Sessions ---


def test_indian_market_sessions() -> None:
    sv = IndianMarketSessionValidator()
    sv.register_verified_year(2026, {date(2026, 12, 25): "Christmas"}, exchange_code="NSE")
    sv.register_special_session(
        SpecialSession(
            exchange_code="NSE",
            segment="NSE_EQ",
            session_date=date(2026, 11, 8),
            start_ist=time(18, 0),
            end_ist=time(19, 0),
            label="Muhurat Trading",
        )
    )
    # 39 & 40: NSE & BSE regular session
    assert sv.get_session_state(segment="NSE_EQ", timestamp_utc=OPEN_UTC)[0] == MarketSessionState.NORMAL_OPEN
    assert sv.get_session_state(segment="BSE_EQ", timestamp_utc=OPEN_UTC)[0] == MarketSessionState.NORMAL_OPEN
    # 41: Market holiday
    assert sv.get_session_state(segment="NSE_EQ", timestamp_utc=datetime(2026, 12, 25, 5, 0, tzinfo=timezone.utc))[0] == MarketSessionState.HOLIDAY
    # 42: Special session (18:30 IST = 13:00 UTC)
    assert sv.get_session_state(segment="NSE_EQ", timestamp_utc=datetime(2026, 11, 8, 13, 0, tzinfo=timezone.utc))[0] == MarketSessionState.SPECIAL_SESSION
    # 43: Segment-specific pre-open (09:05 IST = 03:35 UTC): NSE_EQ=PRE_OPEN, NSE_FO=CLOSED
    pre_utc = datetime(2026, 12, 9, 3, 35, tzinfo=timezone.utc)
    assert sv.get_session_state(segment="NSE_EQ", timestamp_utc=pre_utc)[0] == MarketSessionState.PRE_OPEN
    assert sv.get_session_state(segment="NSE_FO", timestamp_utc=pre_utc)[0] == MarketSessionState.CLOSED
    # 44: Unknown calendar state
    assert sv.get_session_state(segment="NSE_EQ", timestamp_utc=datetime(2027, 1, 5, 5, 0, tzinfo=timezone.utc), require_verified_calendar=True)[0] == MarketSessionState.UNKNOWN


# --- 45-54: Integration, persistence, isolation, APIs, and safety ---


@pytest.mark.asyncio
async def test_quality_pipeline_persistence_isolation_and_apis() -> None:
    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    reg = seed_default_entitlements(ProviderEntitlementRegistry())
    reg.update_status("UPSTOX", AuthorizationStatus.APPROVED, actor="owner_local", reason="Test")
    policy = DataAccessPolicyService(reg)
    q_engine = MarketDataQualityEngine()

    async with factory() as session:
        ex = (await session.execute(select(Exchange).where(Exchange.exchange_code == "NSE"))).scalar_one_or_none()
        if ex is None:
            ex = Exchange(
                exchange_code="NSE",
                exchange_name="National Stock Exchange of India",
                market=Market.INDIA.value,
                country="IN",
                timezone="Asia/Kolkata",
                currency="INR",
                is_active=True,
            )
            session.add(ex)
            await session.flush()
        inst = (
            await session.execute(
                select(Instrument).where(Instrument.exchange_id == ex.id, Instrument.symbol == "RELIANCE")
            )
        ).scalar_one_or_none()
        if inst is None:
            inst = Instrument(
                exchange_id=ex.id,
                market=Market.INDIA.value,
                asset_class=AssetClass.EQUITY.value,
                symbol="RELIANCE",
                trading_symbol="RELIANCE",
                name="Reliance Industries Limited",
                isin="INE002A01018",
                exchange_instrument_id="NSE_EQ|INE002A01018",
                currency="INR",
            )
            session.add(inst)
        await session.commit()

        settings = Settings(
            _env_file=None,
            APP_ENV="testing",
            DATABASE_URL=TEST_PG_URL,
            REDIS_URL="redis://localhost:6379/0",
        )
        svc = UpstoxPersonalIngestionService(
            session=session,
            provider=UpstoxProvider(settings=settings),
            settings=settings,
            policy_service=policy,
            quality_engine=q_engine,
        )

        # 45: Invalid tick rejected before personal_market_quotes persistence
        bad_tick = UpstoxFeedTick(
            instrument_key="NSE_EQ|INE002A01018",
            feed_mode="full",
            ltp=Decimal("-5"),
            depth=[UpstoxDepthLevel(bid_price=Decimal("100"), bid_quantity=5, ask_price=Decimal("101"), ask_quantity=5)],
            source_timestamp_utc=OPEN_UTC,
            exchange_timestamp_ist="2026-12-09T10:30:00+05:30",
            received_timestamp=OPEN_UTC,
        )
        res_bad = await svc.persist_feed_tick(bad_tick)
        assert res_bad.outcome == ValidationOutcome.REJECTED
        assert (await session.execute(select(func.count()).select_from(PersonalMarketQuote))).scalar_one() == 0
        assert (await session.execute(select(func.count()).select_from(PersonalMarketDataRejection))).scalar_one() == 1

        # 46: Valid tick reaches personal_market_quotes, personal_depth_snapshots, personal_market_data_quality
        good_tick = UpstoxFeedTick(
            instrument_key="NSE_EQ|INE002A01018",
            feed_mode="full",
            ltp=Decimal("1285"),
            depth=[UpstoxDepthLevel(bid_price=Decimal("1284"), bid_quantity=5, ask_price=Decimal("1285"), ask_quantity=5)],
            source_timestamp_utc=OPEN_UTC,
            exchange_timestamp_ist="2026-12-09T10:30:00+05:30",
            received_timestamp=OPEN_UTC,
        )
        res_good = await svc.persist_feed_tick(good_tick)
        assert res_good.outcome == ValidationOutcome.ACCEPTED
        assert (await session.execute(select(func.count()).select_from(PersonalMarketQuote))).scalar_one() == 1
        assert (await session.execute(select(func.count()).select_from(PersonalDepthSnapshot))).scalar_one() == 1
        assert (await session.execute(select(func.count()).select_from(PersonalMarketDataQuality))).scalar_one() == 1

        # 49: Zero shared Upstox leakage
        assert (await session.execute(select(func.count()).select_from(MarketQuote).where(MarketQuote.provider_code == "UPSTOX"))).scalar_one() == 0

        # 51: Entitlement revocation blocks ingestion
        reg.revoke("UPSTOX", actor="owner_local", reason="Revoked in test")
        with pytest.raises(DataAccessDeniedError):
            await svc.persist_feed_tick(good_tick)

        # Cleanup
        await session.execute(delete(PersonalMarketDataRejection))
        await session.execute(delete(PersonalMarketDataQuality))
        await session.execute(delete(PersonalDepthSnapshot))
        await session.execute(delete(PersonalMarketQuote))
        await session.execute(delete(Instrument))
        await session.execute(delete(Exchange))
        await session.commit()
    await engine.dispose()

    # Quality API verification
    app = create_app(
        settings=Settings(
            _env_file=None,
            APP_ENV="testing",
            DATABASE_URL=TEST_PG_URL,
            REDIS_URL="redis://localhost:6379/0",
        )
    )
    app.state.quality_engine = q_engine
    with TestClient(app) as client:
        assert client.get("/api/v1/market-data/quality/overview").status_code == 200
        assert client.get("/api/v1/market-data/quality/providers").status_code == 200
        assert client.get("/api/v1/market-data/quality/instruments").status_code == 200
        assert client.get("/api/v1/market-data/quality/instruments/NSE_EQ|INE002A01018").status_code == 200
        assert client.get("/api/v1/market-data/quality/rejections").status_code == 200
        assert client.get("/api/v1/market-data/quality/staleness").status_code == 200
        assert client.get("/api/v1/market-data/quality/sessions").status_code == 200
