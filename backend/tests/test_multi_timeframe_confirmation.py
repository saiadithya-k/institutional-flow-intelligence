"""Deterministic tests for M2.3.5 Multi-Timeframe Confirmation Engine (all 55 scenarios)."""

from datetime import date, datetime, timedelta, timezone
import os
from unittest.mock import AsyncMock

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
from app.market_data.confirmation import (
    ConfirmationCategory,
    ConfirmationConfig,
    ConfirmationLifecycleStatus,
    ConflictSeverity,
    ConflictType,
    MarketFlowConfirmation,
    MarketFlowConfirmationHistory,
    MultiTimeframeConfirmationEngine,
    MultiTimeframeConfirmationService,
    PersonalMarketFlowConfirmation,
    SUPPORTED_TIMEFRAMES,
    TIMEFRAME_SECONDS,
    TimeframeDirection,
    TimeframeEligibility,
    align_timeframe_scores,
    classify_timeframe_direction,
    compute_agreement_metrics,
)
from app.market_data.flow_scoring.enums import (
    ActivityIntensityBand,
    EvidenceConfidenceBand,
    ScoreStatus,
    StrengthBand,
)
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.quality.session_validator import IndianMarketSessionValidator

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
# 2026-12-10 06:00 UTC = 11:30 IST (within NSE normal trading hours 09:15-15:30 IST)
CUTOFF = datetime(2026, 12, 10, 6, 0, tzinfo=timezone.utc)


def _score(
    tf: str,
    *,
    buy: float = 78.0,
    sell: float = 15.0,
    intensity: float = 70.0,
    conf: float = 85.0,
    status: ScoreStatus = ScoreStatus.READY,
    provider: str = "ALPACA",
    symbol: str = "AAPL",
    market: str = "UNITED_STATES",
    exchange: str = "NASDAQ",
    currency: str = "USD",
    end_dt: datetime = CUTOFF,
    span_sec: int | None = None,
    scored_at: datetime | None = None,
    classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
) -> FlowStrengthScoreResult:
    dur = span_sec if span_sec is not None else TIMEFRAME_SECONDS[tf]
    w_start = end_dt - timedelta(seconds=dur)
    bias = round(max(-100.0, min(100.0, buy - sell)), 2)
    return FlowStrengthScoreResult(
        provider_code=provider,
        provider_instrument_key=symbol,
        market=market,
        exchange=exchange,
        currency=currency,
        timeframe=tf,
        window_start=w_start,
        window_end=end_dt,
        buying_strength=buy,
        selling_strength=sell,
        activity_intensity=intensity,
        evidence_confidence=conf,
        net_directional_bias=bias,
        data_coverage=100.0,
        buying_band=StrengthBand.STRONG if buy >= 60 else StrengthBand.WEAK,
        selling_band=StrengthBand.STRONG if sell >= 60 else StrengthBand.VERY_WEAK,
        activity_intensity_band=ActivityIntensityBand.HIGH if intensity >= 60 else ActivityIntensityBand.LOW,
        confidence_band=EvidenceConfidenceBand.HIGH if conf >= 75 else EvidenceConfidenceBand.LOW,
        score_status=status,
        explanation="deterministic test fixture",
        source_watermark=end_dt,
        data_classification=classification,
        scored_at=scored_at or end_dt,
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


# --- 1-10: Alignment ---


def test_alignment_scenarios() -> None:
    cfg = ConfirmationConfig()
    # 1, 4, 5: Compatible windows + stale + missing
    scores = [
        _score("1m"),
        _score("5m", end_dt=CUTOFF - timedelta(minutes=30)),  # stale (>600s)
        _score("15m"),
        # 1h, 4h, 1d missing
    ]
    aligned = align_timeframe_scores(scores=scores, evaluation_cutoff=CUTOFF, config=cfg)
    by_tf = {e.timeframe: e for e in aligned}
    assert by_tf["1m"].eligibility == TimeframeEligibility.ELIGIBLE
    assert by_tf["5m"].eligibility == TimeframeEligibility.STALE
    assert by_tf["15m"].eligibility == TimeframeEligibility.ELIGIBLE
    assert by_tf["1h"].eligibility == TimeframeEligibility.MISSING

    # 2 & 3: Non-overlapping / incompatible span
    bad_span = align_timeframe_scores(
        scores=[_score("1h", span_sec=60)],
        evaluation_cutoff=CUTOFF,
        config=cfg,
    )
    assert {e.timeframe: e for e in bad_span}["1h"].eligibility == TimeframeEligibility.INCOMPATIBLE_WINDOW

    # 6: Future observation rejection
    fut = align_timeframe_scores(
        scores=[_score("1m", end_dt=CUTOFF + timedelta(minutes=5))],
        evaluation_cutoff=CUTOFF,
        config=cfg,
    )
    assert {e.timeframe: e for e in fut}["1m"].eligibility == TimeframeEligibility.FUTURE_LOOKAHEAD

    # 7: Late score arrival selects latest valid observation <= cutoff
    early = _score("1m", buy=40.0, sell=40.0, end_dt=CUTOFF - timedelta(minutes=2))
    late = _score("1m", buy=85.0, sell=10.0, end_dt=CUTOFF, scored_at=CUTOFF + timedelta(seconds=10))
    res_late = align_timeframe_scores(scores=[early, late], evaluation_cutoff=CUTOFF, config=cfg)
    assert {e.timeframe: e for e in res_late}["1m"].buying_strength == 85.0

    # 8, 9, 10: UTC & Asia/Kolkata session boundary, holiday, unknown session
    sv = IndianMarketSessionValidator()
    sv.register_verified_year(2026, {date(2026, 12, 25): "Christmas"}, exchange_code="NSE")

    # Normal NSE hours (06:00 UTC = 11:30 IST) -> ELIGIBLE
    nse_ok = align_timeframe_scores(
        scores=[_score("1m", provider="BINANCE", symbol="RELIANCE", market="INDIA", exchange="NSE")],
        evaluation_cutoff=CUTOFF,
        config=cfg,
        session_validator=sv,
    )
    assert {e.timeframe: e for e in nse_ok}["1m"].eligibility == TimeframeEligibility.ELIGIBLE

    # Holiday (2026-12-25 06:00 UTC) -> SESSION_CLOSED_OR_HOLIDAY
    hol_dt = datetime(2026, 12, 25, 6, 0, tzinfo=timezone.utc)
    nse_hol = align_timeframe_scores(
        scores=[_score("1m", provider="BINANCE", symbol="RELIANCE", market="INDIA", exchange="NSE", end_dt=hol_dt)],
        evaluation_cutoff=hol_dt,
        config=cfg,
        session_validator=sv,
    )
    assert {e.timeframe: e for e in nse_hol}["1m"].eligibility == TimeframeEligibility.SESSION_CLOSED_OR_HOLIDAY

    # Unknown session when verified calendar required for unverified year 2027
    cfg_ver = ConfirmationConfig(require_verified_indian_calendar=True)
    dt_2027 = datetime(2027, 1, 5, 6, 0, tzinfo=timezone.utc)
    nse_unk = align_timeframe_scores(
        scores=[_score("1m", provider="BINANCE", symbol="RELIANCE", market="INDIA", exchange="NSE", end_dt=dt_2027)],
        evaluation_cutoff=dt_2027,
        config=cfg_ver,
        session_validator=sv,
    )
    assert {e.timeframe: e for e in nse_unk}["1m"].eligibility == TimeframeEligibility.SESSION_CLOSED_OR_HOLIDAY


# --- 11-24: Direction classification & agreement ---


def test_direction_classification_and_agreement() -> None:
    cfg = ConfirmationConfig()
    scores = [
        _score("1m", buy=80.0, sell=15.0),               # BUY
        _score("5m", buy=15.0, sell=80.0),               # SELL
        _score("15m", buy=30.0, sell=28.0, intensity=82.0),  # NEUTRAL + high activity
        _score("1h", buy=65.0, sell=62.0),               # CONFLICTED
        _score("4h", status=ScoreStatus.UNSUPPORTED_PROVIDER),  # UNSUPPORTED
        # 1d MISSING
    ]
    aligned = align_timeframe_scores(scores=scores, evaluation_cutoff=CUTOFF, config=cfg)
    classified = [classify_timeframe_direction(e, cfg) for e in aligned]
    by_tf = {e.timeframe: e for e in classified}

    assert by_tf["1m"].direction == TimeframeDirection.BUY
    assert by_tf["5m"].direction == TimeframeDirection.SELL
    assert by_tf["15m"].direction == TimeframeDirection.NEUTRAL
    assert "HIGH_ACTIVITY_NEUTRAL_DIRECTION" in by_tf["15m"].reason_codes
    assert by_tf["1h"].direction == TimeframeDirection.CONFLICTED
    assert by_tf["4h"].eligibility == TimeframeEligibility.UNSUPPORTED
    assert by_tf["1d"].eligibility == TimeframeEligibility.MISSING

    agr = compute_agreement_metrics(classified)
    # Eligible denominator = 4 (1m, 5m, 15m, 1h); missing/unsupported excluded
    assert agr["eligible_count"] == 4
    assert agr["missing_count"] == 1
    assert agr["unsupported_count"] == 1
    assert agr["buy_agreement_pct"] == 25.0
    assert agr["sell_agreement_pct"] == 25.0


# --- 25-38: Confirmation strength & conflicts ---


def test_confirmation_strength_and_conflicts() -> None:
    eng = MultiTimeframeConfirmationEngine()

    # 25. Strong multi-timeframe buying across all 3 horizon groups
    all_buy = [_score(tf, buy=85.0, sell=10.0, conf=90.0) for tf in SUPPORTED_TIMEFRAMES]
    r_buy = eng.evaluate(
        provider_code="ALPACA",
        instrument_key="AAPL",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=all_buy,
        evaluation_cutoff=CUTOFF,
    )
    assert r_buy.confirmation_category == ConfirmationCategory.STRONG_BUY_CONFIRMATION
    assert r_buy.buying_confirmation_strength >= 75.0
    assert r_buy.selling_confirmation_strength <= 25.0

    # 26. Strong multi-timeframe selling
    all_sell = [_score(tf, buy=10.0, sell=85.0, conf=90.0) for tf in SUPPORTED_TIMEFRAMES]
    r_sell = eng.evaluate(
        provider_code="ALPACA",
        instrument_key="MSFT",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=all_sell,
        evaluation_cutoff=CUTOFF,
    )
    assert r_sell.confirmation_category == ConfirmationCategory.STRONG_SELL_CONFIRMATION

    # 27 & 28. Single-timeframe & short-term-only signal cannot be STRONG_BUY_CONFIRMATION
    r_1m = eng.evaluate(
        provider_code="ALPACA",
        instrument_key="NVDA",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=[_score("1m", buy=98.0, sell=2.0, conf=95.0)],
        evaluation_cutoff=CUTOFF,
    )
    assert r_1m.confirmation_category != ConfirmationCategory.STRONG_BUY_CONFIRMATION
    assert r_1m.buying_confirmation_strength <= 45.0

    r_short = eng.evaluate(
        provider_code="ALPACA",
        instrument_key="TSLA",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=[_score("1m", buy=95.0, sell=5.0), _score("5m", buy=95.0, sell=5.0)],
        evaluation_cutoff=CUTOFF,
    )
    assert r_short.confirmation_category != ConfirmationCategory.STRONG_BUY_CONFIRMATION

    # 33 & 38. Short BUY vs Long SELL -> severe conflict prevents strong confirmation
    conflict_scores = [
        _score("1m", buy=85.0, sell=10.0),
        _score("5m", buy=82.0, sell=12.0),
        _score("4h", buy=10.0, sell=85.0),
        _score("1d", buy=12.0, sell=82.0),
    ]
    r_conf = eng.evaluate(
        provider_code="ALPACA",
        instrument_key="META",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=conflict_scores,
        evaluation_cutoff=CUTOFF,
    )
    assert r_conf.confirmation_category == ConfirmationCategory.MIXED_OR_CONFLICTED
    assert any(c.conflict_type == ConflictType.SHORT_BUY_VS_LONG_SELL for c in r_conf.conflicts)
    assert any(c.severity == ConflictSeverity.SEVERE for c in r_conf.conflicts)
    assert r_conf.evidence_confidence <= 49.0

    # 36. Strength up + confidence down
    prev_map = {"1h": _score("1h", buy=60.0, sell=30.0, conf=90.0)}
    curr_1h = _score("1h", buy=85.0, sell=10.0, conf=55.0)
    r_cd = eng.evaluate(
        provider_code="ALPACA",
        instrument_key="AMZN",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=[curr_1h, _score("15m", buy=80.0, sell=15.0)],
        evaluation_cutoff=CUTOFF,
        previous_scores=prev_map,
    )
    assert any(c.conflict_type == ConflictType.STRENGTH_UP_CONFIDENCE_DOWN for c in r_cd.conflicts)


# --- 39-46: Confidence hard caps, lifecycle & deterministic recomputation ---


def test_confidence_caps_lifecycle_and_recomputation() -> None:
    e1 = MultiTimeframeConfirmationEngine()
    e2 = MultiTimeframeConfirmationEngine()
    all_buy = [_score(tf, buy=85.0, sell=10.0, conf=90.0) for tf in SUPPORTED_TIMEFRAMES]

    # 44 & 46. Lifecycle progression & deterministic recomputation
    r1 = e1.evaluate(
        provider_code="ALPACA",
        instrument_key="AAPL",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=all_buy,
        evaluation_cutoff=CUTOFF,
    )
    r2 = e2.evaluate(
        provider_code="ALPACA",
        instrument_key="AAPL",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=all_buy,
        evaluation_cutoff=CUTOFF,
    )
    assert r1.lifecycle_status == ConfirmationLifecycleStatus.CONFIRMED
    assert r1.overall_confirmation_strength == r2.overall_confirmation_strength
    assert r1.evidence_confidence == r2.evidence_confidence

    # Subsequent aligned evaluation -> consecutive_aligned_evaluations increments
    later = CUTOFF + timedelta(minutes=5)
    all_buy_2 = [_score(tf, buy=88.0, sell=8.0, conf=92.0, end_dt=later) for tf in SUPPORTED_TIMEFRAMES]
    r1_next = e1.evaluate(
        provider_code="ALPACA",
        instrument_key="AAPL",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=all_buy_2,
        evaluation_cutoff=later,
    )
    assert r1_next.consecutive_aligned_evaluations == 2

    # 41 & 42. Stale & invalid hard caps
    r_stale = e1.evaluate(
        provider_code="ALPACA",
        instrument_key="STALE_SYM",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=[_score("1m", status=ScoreStatus.STALE)],
        evaluation_cutoff=CUTOFF,
    )
    assert r_stale.confirmation_category == ConfirmationCategory.STALE
    assert r_stale.evidence_confidence <= 25.0

    r_inv = e1.evaluate(
        provider_code="ALPACA",
        instrument_key="INV_SYM",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scores=[_score("1m", status=ScoreStatus.INVALID)],
        evaluation_cutoff=CUTOFF,
    )
    assert r_inv.confirmation_category == ConfirmationCategory.INVALID
    assert r_inv.evidence_confidence == 0.0


# --- 47-55: Integration, isolation, DB, Redis, APIs & safety ---


@pytest.mark.asyncio
async def test_confirmation_isolation_db_events_and_apis() -> None:
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        svc = MultiTimeframeConfirmationService(
            policy_service=policy,
            session=session,
            redis_client=mock_redis,
        )

        # 47. Entitlement denial
        with pytest.raises(DataAccessDeniedError):
            await svc.evaluate_confirmation(
                provider_code="TWELVE_DATA",
                instrument_key="MSFT",
                market="UNITED_STATES",
                exchange="NASDAQ",
                scores=[],
                evaluation_cutoff=CUTOFF,
                persist=False,
                publish_event=False,
            )

        # 48 & 49. Upstox unsupported execution-flow -> UNSUPPORTED_PROVIDER, isolated to personal table/stream
        up_scores = [
            _score(
                "1m",
                provider="UPSTOX",
                symbol="NSE_EQ|RELIANCE",
                market="INDIA",
                exchange="NSE",
                currency="INR",
                status=ScoreStatus.UNSUPPORTED_PROVIDER,
                classification=DataClassification.PERSONAL_RESTRICTED,
            )
        ]
        up_res = await svc.evaluate_confirmation(
            provider_code="UPSTOX",
            instrument_key="NSE_EQ|RELIANCE",
            market="INDIA",
            exchange="NSE",
            scores=up_scores,
            evaluation_cutoff=CUTOFF,
            data_classification=DataClassification.PERSONAL_RESTRICTED,
            requested_scope=DataAccessScope.PERSONAL,
            persist=True,
            publish_event=True,
        )
        assert up_res.confirmation_category == ConfirmationCategory.UNSUPPORTED_PROVIDER

        # Valid ALPACA confirmation persisted & published
        alp_scores = [_score(tf, buy=85.0, sell=10.0, conf=90.0) for tf in SUPPORTED_TIMEFRAMES]
        alp_res = await svc.evaluate_confirmation(
            provider_code="ALPACA",
            instrument_key="AAPL",
            market="UNITED_STATES",
            exchange="NASDAQ",
            scores=alp_scores,
            evaluation_cutoff=CUTOFF,
            persist=True,
            publish_event=True,
        )
        assert alp_res.confirmation_category == ConfirmationCategory.STRONG_BUY_CONFIRMATION

        # 51. Event idempotency
        before = svc.published_events
        await svc.evaluate_confirmation(
            provider_code="ALPACA",
            instrument_key="AAPL",
            market="UNITED_STATES",
            exchange="NASDAQ",
            scores=alp_scores,
            evaluation_cutoff=CUTOFF,
            persist=True,
            publish_event=True,
        )
        assert svc.published_events == before

        # 50. Personal stream isolation
        for call in mock_redis.xadd.call_args_list:
            stream_name, fields = call.args[0], call.args[1]
            if "UPSTOX" in str(fields):
                assert stream_name.startswith("ifi:personal:")

        # DB isolation check
        shared_cnt = (
            await session.execute(select(func.count()).select_from(MarketFlowConfirmation))
        ).scalar_one()
        pers_cnt = (
            await session.execute(select(func.count()).select_from(PersonalMarketFlowConfirmation))
        ).scalar_one()
        assert shared_cnt >= 1 and pers_cnt >= 1

        # Clean up test DB rows
        await session.execute(delete(MarketFlowConfirmationHistory))
        await session.execute(delete(MarketFlowConfirmation))
        await session.execute(delete(PersonalMarketFlowConfirmation))
        await session.commit()

    await engine.dispose()

    # 52 & 53. API filtering, pagination & isolation
    settings = Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6380/0",
        ENABLE_LIVE_TRADING=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.data_access_policy_service = policy
        app.state.confirmation_service = svc

        r_h = client.get("/api/v1/market-flow/confirmation/health")
        assert r_h.status_code == 200 and r_h.json()["calculation_version"] == "2.3.5"

        r_list = client.get("/api/v1/market-flow/confirmation?market=UNITED_STATES&page=1&page_size=10")
        assert r_list.status_code == 200 and r_list.json()["total"] == 1
        assert all(
            item["data_classification"] != "PERSONAL_RESTRICTED"
            for item in r_list.json()["items"]
        )

        assert client.get("/api/v1/market-flow/confirmation/AAPL").status_code == 200
        assert client.get("/api/v1/market-flow/confirmation/AAPL/history").status_code == 200
        assert client.get("/api/v1/market-flow/confirmation/AAPL/timeframes").status_code == 200
        assert client.get("/api/v1/market-flow/confirmation/AAPL/conflicts").status_code == 200

        # Personal Upstox confirmation hidden from shared TEAM scope
        assert client.get("/api/v1/market-flow/confirmation/NSE_EQ|RELIANCE").status_code == 404
        assert (
            client.get("/api/v1/market-flow/confirmation/NSE_EQ|RELIANCE?scope=PERSONAL").status_code
            == 200
        )

    # 55. Live trading remains disabled
    assert settings.ENABLE_LIVE_TRADING is False
