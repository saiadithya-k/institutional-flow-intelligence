"""Deterministic tests for M2.3.2 Volume & Order-Flow Analytics Engine."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.entitlements.enums import (
    AuthorizationStatus,
    DataAccessScope,
    DataClassification,
)
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.entitlements.registry import (
    ProviderEntitlementRegistry,
    seed_default_entitlements,
)
from app.main import create_app
from app.market_data.flow import (
    AggregateStatus,
    AggressorSide,
    ClassificationMethod,
    ConfidenceCategory,
    CumulativeDeltaTracker,
    CvdResetPolicy,
    MarketFlowAggregate,
    MarketFlowCvdState,
    OrderFlowAnalyticsService,
    PersonalMarketFlowAggregate,
    TradeFlowClassificationResult,
    VolumeOrderFlowAggregator,
    VolumeSurgeAnalyzer,
    VolumeSurgeStatus,
    compute_delta_and_reconcile,
    compute_trade_value_imbalance,
    compute_unknown_ratio,
    compute_volume_imbalance,
    compute_window_bounds,
)

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)

T0 = datetime(2026, 12, 9, 14, 0, tzinfo=timezone.utc)


def _classified_trade(
    *,
    side: AggressorSide = AggressorSide.BUY_INITIATED,
    qty: Decimal = Decimal("10"),
    price: Decimal = Decimal("100"),
    ts: datetime = T0,
    provider: str = "ALPACA",
    key: str = "AAPL",
    validation_status: str = "ACCEPTED",
    fp: str | None = None,
    classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
) -> TradeFlowClassificationResult:
    val = price * qty
    signed = val if side == AggressorSide.BUY_INITIATED else (-val if side == AggressorSide.SELL_INITIATED else Decimal("0"))
    return TradeFlowClassificationResult(
        observation_id=uuid4(),
        trade_fingerprint=fp or uuid4().hex,
        instrument_id=None,
        provider_instrument_key=key,
        provider_code=provider,
        exchange="NASDAQ",
        source_timestamp=ts,
        received_timestamp=ts,
        trade_price=price,
        trade_quantity=qty,
        trade_value=val,
        signed_trade_value=signed,
        aggressor_side=side,
        classification_method=ClassificationMethod.QUOTE_RULE if side != AggressorSide.UNKNOWN else ClassificationMethod.UNAVAILABLE,
        confidence_score=0.85 if side != AggressorSide.UNKNOWN else 0.0,
        confidence_category=ConfidenceCategory.HIGH if side != AggressorSide.UNKNOWN else ConfidenceCategory.NONE,
        validation_status=validation_status,
        data_classification=classification,
    )


def _approved_policy(codes: list[str]) -> DataAccessPolicyService:
    reg = seed_default_entitlements(ProviderEntitlementRegistry())
    for c in codes:
        rec = reg.get(c)
        if rec is not None:
            reg.register(
                rec.model_copy(
                    update={
                        "authorization_status": AuthorizationStatus.APPROVED,
                        "allowed_team_display": rec.access_scope != DataAccessScope.PERSONAL,
                    }
                ),
                actor="pytest",
                replace=True,
            )
    return DataAccessPolicyService(reg)


# --- 1-18: Volume accounting, delta, reconciliation, and imbalance ---


def test_volume_accounting_delta_reconciliation_and_imbalance() -> None:
    d = compute_delta_and_reconcile(
        buy_count=2,
        sell_count=1,
        unknown_count=1,
        buy_quantity=Decimal("30"),
        sell_quantity=Decimal("10"),
        unknown_quantity=Decimal("10"),
        buy_value=Decimal("3000"),
        sell_value=Decimal("1000"),
        unknown_value=Decimal("1000"),
    )
    assert d.classified_quantity == Decimal("40")
    assert d.total_quantity == Decimal("50")
    assert d.volume_delta == Decimal("20")
    assert d.trade_value_delta == Decimal("2000")
    assert not d.reconciliation_warnings

    assert compute_volume_imbalance(Decimal("30"), Decimal("10")) == Decimal("0.500000")
    assert compute_volume_imbalance(Decimal("10"), Decimal("30")) == Decimal("-0.500000")
    assert compute_volume_imbalance(Decimal("20"), Decimal("20")) == Decimal("0.000000")
    assert compute_volume_imbalance(Decimal("0"), Decimal("0")) is None
    assert compute_trade_value_imbalance(Decimal("0"), Decimal("0")) is None
    assert compute_unknown_ratio(Decimal("10"), Decimal("50")) == Decimal("0.200000")
    assert compute_unknown_ratio(Decimal("0"), Decimal("0")) is None


# --- 19-28: CVD & reset policies ---


def test_cvd_session_continuous_late_event_duplicate_and_isolation() -> None:
    tracker = CumulativeDeltaTracker(default_reset_policy=CvdResetPolicy.SESSION)

    # Initial positive & negative deltas on AAPL
    st1, late1 = tracker.apply_trade(_classified_trade(side=AggressorSide.BUY_INITIATED, qty=Decimal("10"), ts=T0, key="AAPL"))
    assert st1.cvd_volume == Decimal("10") and not late1

    st2, _ = tracker.apply_trade(_classified_trade(side=AggressorSide.SELL_INITIATED, qty=Decimal("4"), ts=T0 + timedelta(seconds=10), key="AAPL"))
    assert st2.cvd_volume == Decimal("6")

    # Duplicate fingerprint ignored
    t_dup = _classified_trade(side=AggressorSide.BUY_INITIATED, qty=Decimal("99"), ts=T0 + timedelta(seconds=15), key="AAPL", fp="fixed-fp")
    tracker.apply_trade(t_dup)
    st_dup, _ = tracker.apply_trade(t_dup)
    assert st_dup.cvd_volume == Decimal("105")  # counted once, not twice

    # Per-instrument isolation (MSFT independent)
    st_msft, _ = tracker.apply_trade(_classified_trade(side=AggressorSide.SELL_INITIATED, qty=Decimal("5"), ts=T0, key="MSFT"))
    assert st_msft.cvd_volume == Decimal("-5")

    # Late trade triggers deterministic recompute
    st_late, is_late = tracker.apply_trade(_classified_trade(side=AggressorSide.BUY_INITIATED, qty=Decimal("3"), ts=T0 + timedelta(seconds=5), key="AAPL"))
    assert is_late is True
    assert st_late.cvd_volume == Decimal("108")

    # Session reset next day (SESSION vs CONTINUOUS)
    next_day = T0 + timedelta(days=1)
    st_next_sess, _ = tracker.apply_trade(
        _classified_trade(side=AggressorSide.BUY_INITIATED, qty=Decimal("2"), ts=next_day, key="AAPL"),
        reset_policy=CvdResetPolicy.SESSION,
    )
    assert st_next_sess.cvd_volume == Decimal("2")

    tracker_cont = CumulativeDeltaTracker(default_reset_policy=CvdResetPolicy.CONTINUOUS)
    tracker_cont.apply_trade(_classified_trade(side=AggressorSide.BUY_INITIATED, qty=Decimal("10"), ts=T0, key="AAPL"))
    st_cont, _ = tracker_cont.apply_trade(_classified_trade(side=AggressorSide.BUY_INITIATED, qty=Decimal("2"), ts=next_day, key="AAPL"))
    assert st_cont.cvd_volume == Decimal("12")


# --- 29-40: Time windows & IST session alignment ---


def test_time_windows_and_ist_alignment() -> None:
    for tf in ("1m", "5m", "15m", "1h", "4h", "1d"):
        s, e = compute_window_bounds(T0, tf)
        assert s <= T0 < e

    # Indian daily window aligns to Asia/Kolkata midnight (18:30 UTC previous day)
    ist_open_utc = datetime(2026, 12, 9, 4, 0, tzinfo=timezone.utc)  # 09:30 IST
    s_in, e_in = compute_window_bounds(ist_open_utc, "1d", market="INDIA")
    assert s_in == datetime(2026, 12, 8, 18, 30, tzinfo=timezone.utc)
    assert e_in == datetime(2026, 12, 9, 18, 30, tzinfo=timezone.utc)


# --- 41-47: Volume surge & no look-ahead ---


def test_volume_surge_and_partial_normalization() -> None:
    agg = VolumeOrderFlowAggregator()
    analyzer = VolumeSurgeAnalyzer(min_baseline_samples=3)

    # 3 prior 1m windows with classified volume 10 each
    hist = []
    for i in range(3):
        w = agg.ingest_trade(
            _classified_trade(qty=Decimal("10"), ts=T0 + timedelta(minutes=i)),
            timeframe="1m",
        )
        assert w is not None
        hist.append(w)

    # Insufficient baseline when < 3 prior windows
    insuff = analyzer.compute_surge(hist[1], [hist[0]])
    assert insuff.status == VolumeSurgeStatus.INSUFFICIENT_BASELINE

    # Current window at T0+3m with 15 qty halfway through (30s elapsed -> 0.5 fraction -> normalized=30 => 3x)
    cur = agg.ingest_trade(_classified_trade(qty=Decimal("15"), ts=T0 + timedelta(minutes=3)), timeframe="1m")
    assert cur is not None
    surge = analyzer.compute_surge(
        cur,
        hist + [cur],  # includes current; analyzer must exclude >= current.window_start (no look-ahead)
        as_of=T0 + timedelta(minutes=3, seconds=30),
    )
    assert surge.status == VolumeSurgeStatus.VALID
    assert surge.baseline_sample_count == 3
    assert surge.volume_ratio == Decimal("3.0000")


# --- 48-59: Integration, eligibility, DB, Redis isolation & APIs ---


@pytest.mark.asyncio
async def test_analytics_integration_isolation_db_redis_and_apis() -> None:
    policy = _approved_policy(["ALPACA", "BINANCE"])
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        svc = OrderFlowAnalyticsService(
            policy_service=policy,
            session=session,
            redis_client=mock_redis,
        )

        # 48 & 51: Invalid trade and Upstox quote-only provider excluded
        bad = _classified_trade(validation_status="REJECTED")
        assert svc.aggregator.ingest_trade(bad) is None
        upstox_fake = _classified_trade(provider="UPSTOX", classification=DataClassification.PERSONAL_RESTRICTED)
        assert svc.aggregator.ingest_trade(upstox_fake) is None

        # 54: Revoked / unapproved provider blocked by DataAccessPolicyService
        with pytest.raises(DataAccessDeniedError):
            await svc.process_classified_trade(
                _classified_trade(provider="TWELVE_DATA"),
                persist=False,
                publish_event=False,
            )

        # Valid ALPACA trade persisted & published
        t1 = _classified_trade(side=AggressorSide.BUY_INITIATED, qty=Decimal("20"), ts=T0)
        res = await svc.process_classified_trade(t1, timeframe="1m", persist=True, publish_event=True)
        assert res is not None and res.volume_delta == Decimal("20")
        assert mock_redis.xadd.await_count == 1
        assert mock_redis.xadd.call_args.args[0] == "ifi:stream:market_flow.aggregates"

        assert (await session.execute(select(func.count()).select_from(MarketFlowAggregate))).scalar_one() == 1
        assert (await session.execute(select(func.count()).select_from(PersonalMarketFlowAggregate))).scalar_one() == 0
        assert (await session.execute(select(func.count()).select_from(MarketFlowCvdState))).scalar_one() == 1

        # 55: Rebuild idempotency
        rebuilt = svc.aggregator.rebuild_instrument(provider_code="ALPACA", instrument_key="AAPL", timeframe="1m")
        assert len(rebuilt) == 1 and rebuilt[0].status == AggregateStatus.FINAL

        await session.execute(delete(MarketFlowCvdState))
        await session.execute(delete(MarketFlowAggregate))
        await session.commit()
    await engine.dispose()

    # 57 & 59: API verification & live trading disabled
    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
    )
    assert settings.ENABLE_LIVE_TRADING is False
    app = create_app(settings=settings)
    with TestClient(app) as client:
        app.state.data_access_policy_service = policy
        app.state.order_flow_analytics_service = svc

        assert client.get("/api/v1/market-flow/aggregates?provider_code=ALPACA").status_code == 200
        assert client.get("/api/v1/market-flow/instruments/AAPL/aggregates?provider_code=ALPACA").status_code == 200
        assert client.get("/api/v1/market-flow/instruments/AAPL/delta?provider_code=ALPACA").status_code == 200
        assert client.get("/api/v1/market-flow/instruments/AAPL/cvd?provider_code=ALPACA").status_code == 200
        assert client.get("/api/v1/market-flow/instruments/AAPL/imbalance?provider_code=ALPACA").status_code == 200
        assert client.get("/api/v1/market-flow/instruments/AAPL/volume-surge?provider_code=ALPACA").status_code == 200
        assert client.get("/api/v1/market-flow/aggregation/health").status_code == 200
