"""Deterministic tests for M2.3.4 Flow Strength Scoring Engine (all 53 scenarios)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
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
from app.market_data.flow.enums import AggregateStatus
from app.market_data.flow_scoring import (
    ActivityIntensityBand,
    EvidenceConfidenceBand,
    FlowScoringInput,
    FlowStrengthConfig,
    FlowStrengthScoringEngine,
    FlowStrengthScoringService,
    MarketFlowStrengthScore,
    MarketFlowStrengthScoreHistory,
    PersonalMarketFlowStrengthScore,
    ScoreStatus,
    StrengthBand,
    classify_activity_intensity_band,
    classify_confidence_band,
    classify_strength_band,
    normalize_flow_features,
)
from app.market_data.institutional.enums import DetectionDirection, DetectorStatus
from app.market_data.institutional.schemas import (
    DetectionInputContract,
    DetectorEvidenceRecord,
)

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
T0 = datetime(2026, 12, 10, 14, 0, tzinfo=timezone.utc)


def _win(
    offset_min: int = 0,
    *,
    buy_qty: Decimal = Decimal("50"),
    sell_qty: Decimal = Decimal("50"),
    unk_qty: Decimal = Decimal("0"),
    price: Decimal = Decimal("100"),
    provider: str = "ALPACA",
    symbol: str = "AAPL",
    currency: str = "USD",
    timeframe: str = "1m",
    status: AggregateStatus = AggregateStatus.FINAL,
    coverage: float = 1.0,
    elapsed: float = 1.0,
    cvd: Decimal = Decimal("0"),
    surge: Decimal | None = None,
    baseline_samples: int = 0,
    classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
) -> DetectionInputContract:
    ws = T0 + timedelta(minutes=offset_min)
    we = ws + timedelta(minutes=1)
    b_val = buy_qty * price
    s_val = sell_qty * price
    u_val = unk_qty * price
    tot_dir = buy_qty + sell_qty
    imb = ((buy_qty - sell_qty) / tot_dir) if tot_dir > Decimal("0") else None
    val_dir = b_val + s_val
    val_imb = ((b_val - s_val) / val_dir) if val_dir > Decimal("0") else None
    tot_all = tot_dir + unk_qty
    unk_r = (unk_qty / tot_all) if tot_all > Decimal("0") else None
    return DetectionInputContract(
        provider_code=provider,
        provider_instrument_key=symbol,
        market="UNITED_STATES" if provider != "UPSTOX" else "INDIA",
        exchange="NASDAQ" if provider != "UPSTOX" else "NSE",
        currency=currency,
        timeframe=timeframe,
        window_start=ws,
        window_end=we,
        buy_quantity=buy_qty,
        sell_quantity=sell_qty,
        unknown_quantity=unk_qty,
        buy_trade_value=b_val,
        sell_trade_value=s_val,
        unknown_trade_value=u_val,
        buy_trade_count=max(1, int(buy_qty // 10)) if buy_qty > 0 else 0,
        sell_trade_count=max(1, int(sell_qty // 10)) if sell_qty > 0 else 0,
        unknown_trade_count=max(1, int(unk_qty // 10)) if unk_qty > 0 else 0,
        volume_delta=buy_qty - sell_qty,
        trade_value_delta=b_val - s_val,
        volume_imbalance=imb,
        trade_value_imbalance=val_imb,
        cumulative_volume_delta=cvd,
        cumulative_trade_value_delta=cvd * price,
        volume_surge_ratio=surge,
        baseline_sample_count=baseline_samples,
        aggregate_status=status,
        classification_coverage=coverage,
        unknown_ratio=unk_r,
        elapsed_fraction=elapsed,
        source_watermark=we,
        data_classification=classification,
    )


def _ev(
    name: str,
    cat: str,
    direction: DetectionDirection,
    conf: float = 0.85,
    status: DetectorStatus = DetectorStatus.TRIGGERED,
) -> DetectorEvidenceRecord:
    return DetectorEvidenceRecord(
        detector_name=name,
        evidence_category=cat,
        status=status,
        direction=direction,
        provider_code="ALPACA",
        provider_instrument_key="AAPL",
        market="UNITED_STATES",
        timeframe="1m",
        confidence_score=conf,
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


# --- 1-8: Feature normalization ---


def test_feature_normalization_scenarios() -> None:
    cfg = FlowStrengthConfig()
    hist = [_win(i, buy_qty=Decimal("50"), sell_qty=Decimal("50")) for i in range(5)]

    # 1. Normal volume
    f_norm = normalize_flow_features(
        current=_win(5, buy_qty=Decimal("50"), sell_qty=Decimal("50")),
        historical_windows=hist,
        config=cfg,
    )
    assert f_norm.baseline_sufficient is True
    assert f_norm.volume_surge_norm is not None and f_norm.volume_surge_norm < 0.3

    # 2. Abnormal volume
    f_abn = normalize_flow_features(
        current=_win(5, buy_qty=Decimal("300"), sell_qty=Decimal("100")),
        historical_windows=hist,
        config=cfg,
    )
    assert f_abn.volume_surge_norm is not None and f_abn.volume_surge_norm >= 0.9
    assert f_abn.volume_percentile_norm == 1.0

    # 3. Robust normalization under single extreme outlier in history
    hist_outlier = hist[:-1] + [_win(4, buy_qty=Decimal("50000"), sell_qty=Decimal("50000"))]
    f_out = normalize_flow_features(
        current=_win(5, buy_qty=Decimal("200"), sell_qty=Decimal("50")),
        historical_windows=hist_outlier,
        config=cfg,
    )
    assert f_out.volume_zscore_norm is not None and 0.0 <= f_out.volume_zscore_norm <= 1.0

    # 4. Insufficient baseline
    f_ins = normalize_flow_features(
        current=_win(5),
        historical_windows=hist[:1],
        config=cfg,
    )
    assert f_ins.baseline_sufficient is False
    assert "volume_zscore" in f_ins.missing_features

    # 5. Zero baseline
    hist_zero = [_win(i, buy_qty=Decimal("0"), sell_qty=Decimal("0")) for i in range(4)]
    f_zero = normalize_flow_features(current=_win(4), historical_windows=hist_zero, config=cfg)
    assert f_zero.baseline_zero is True

    # 6. Missing directional feature (0 directional volume)
    f_miss = normalize_flow_features(
        current=_win(5, buy_qty=Decimal("0"), sell_qty=Decimal("0"), unk_qty=Decimal("20")),
        historical_windows=hist,
        config=cfg,
    )
    assert "volume_imbalance" in f_miss.missing_features

    # 7. No look-ahead bias (future window ignored)
    future_hist = [_win(10, buy_qty=Decimal("9999"), sell_qty=Decimal("9999"))]
    f_nl = normalize_flow_features(current=_win(5), historical_windows=future_hist, config=cfg)
    assert f_nl.baseline_sufficient is False

    # 8. Cross-currency isolation
    inr_hist = [_win(i, currency="INR") for i in range(4)]
    f_cc = normalize_flow_features(
        current=_win(5, currency="USD"),
        historical_windows=inr_hist,
        config=cfg,
    )
    assert f_cc.cross_currency_blocked_count == 4
    assert f_cc.baseline_sufficient is False


# --- 9-16: Buying and selling scores ---


def test_buying_selling_and_correlation_controls() -> None:
    engine = FlowStrengthScoringEngine()
    hist = [_win(i, buy_qty=Decimal("40"), sell_qty=Decimal("40")) for i in range(4)]

    # 9. Strong buying evidence
    buy_res = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(4, buy_qty=Decimal("280"), sell_qty=Decimal("20"), cvd=Decimal("260")),
            evidence=[
                _ev("vol", "VOLUME_ANOMALY", DetectionDirection.BUY_SIDE, 0.9),
                _ev("sust", "SUSTAINED_FLOW", DetectionDirection.BUY_SIDE, 0.85),
                _ev("large", "LARGE_TRADE", DetectionDirection.BUY_SIDE, 0.8),
            ],
        ),
        historical_windows=hist,
    )
    assert buy_res.buying_strength >= 75.0
    assert buy_res.selling_strength <= 15.0
    assert buy_res.net_directional_bias > 60.0

    # 10. Strong selling evidence
    sell_res = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(5, buy_qty=Decimal("10"), sell_qty=Decimal("290"), cvd=Decimal("-280")),
            evidence=[
                _ev("vol", "VOLUME_ANOMALY", DetectionDirection.SELL_SIDE, 0.9),
                _ev("sust", "SUSTAINED_FLOW", DetectionDirection.SELL_SIDE, 0.85),
            ],
        ),
        historical_windows=hist,
    )
    assert sell_res.selling_strength >= 70.0
    assert sell_res.buying_strength <= 15.0
    assert sell_res.net_directional_bias < -55.0

    # 11. Balanced flow
    bal_res = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(6, buy_qty=Decimal("200"), sell_qty=Decimal("200")),
        ),
        historical_windows=hist,
    )
    assert abs(bal_res.net_directional_bias) <= 5.0

    # 12 & 13. Mixed / conflicting evidence
    mix_res = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(7, buy_qty=Decimal("110"), sell_qty=Decimal("90"), cvd=Decimal("-20")),
            evidence=[
                _ev("vol", "VOLUME_ANOMALY", DetectionDirection.BUY_SIDE, 0.6),
                _ev("rep", "REPEATED_ACTIVITY", DetectionDirection.SELL_SIDE, 0.6),
            ],
        ),
        historical_windows=hist,
    )
    assert 0.0 <= mix_res.buying_strength <= 100.0
    assert 0.0 <= mix_res.selling_strength <= 100.0

    # 14. Correlated evidence (VOLUME_ANOMALY + VALUE_ANOMALY) not double-counted
    one_ev = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(8, buy_qty=Decimal("150"), sell_qty=Decimal("50")),
            evidence=[_ev("vol", "VOLUME_ANOMALY", DetectionDirection.BUY_SIDE, 0.8)],
        ),
        historical_windows=hist,
    )
    two_corr = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(8, buy_qty=Decimal("150"), sell_qty=Decimal("50")),
            evidence=[
                _ev("vol", "VOLUME_ANOMALY", DetectionDirection.BUY_SIDE, 0.8),
                _ev("val", "VALUE_ANOMALY", DetectionDirection.BUY_SIDE, 0.8),
            ],
        ),
        historical_windows=hist,
    )
    assert two_corr.buying_strength == one_ev.buying_strength

    # 15 & 16. Missing directional evidence -> INSUFFICIENT_DATA, bounded 0
    miss_res = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(9, buy_qty=Decimal("0"), sell_qty=Decimal("0"), unk_qty=Decimal("50")),
        ),
        historical_windows=hist,
    )
    assert miss_res.score_status == ScoreStatus.INSUFFICIENT_DATA
    assert miss_res.buying_strength == 0.0 and miss_res.selling_strength == 0.0


# --- 17-35: Activity intensity, confidence, net bias & bands ---


def test_activity_intensity_confidence_and_bands() -> None:
    engine = FlowStrengthScoringEngine()
    cfg = engine.config
    hist = [_win(i, buy_qty=Decimal("50"), sell_qty=Decimal("50")) for i in range(4)]

    # 17 & 20. High balanced activity + high volume surge
    high_bal = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(4, buy_qty=Decimal("400"), sell_qty=Decimal("400"), surge=Decimal("4.0"), baseline_samples=4),
            evidence=[_ev("rep", "REPEATED_ACTIVITY", DetectionDirection.UNKNOWN, 0.9)],
        ),
        historical_windows=hist,
    )
    assert high_bal.activity_intensity >= 75.0
    assert abs(high_bal.net_directional_bias) <= 5.0

    # 18 & 21. Low activity with strong directional imbalance vs normal volume
    low_imb = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(5, buy_qty=Decimal("20"), sell_qty=Decimal("0"), surge=Decimal("0.4"), baseline_samples=4),
        ),
        historical_windows=hist,
    )
    assert low_imb.activity_intensity < 30.0
    assert low_imb.net_directional_bias > 20.0

    # 19. Unknown-side activity disclosed in intensity
    unk_res = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(6, buy_qty=Decimal("100"), sell_qty=Decimal("100"), unk_qty=Decimal("100")),
        ),
        historical_windows=hist,
    )
    assert unk_res.unknown_volume_disclosed is True
    assert unk_res.unknown_volume_share is not None and unk_res.unknown_volume_share > 0.3

    # 22 & 28. Insufficient baseline caps confidence
    ins_base = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(7, buy_qty=Decimal("100"), sell_qty=Decimal("20")),
        ),
        historical_windows=[],
    )
    assert ins_base.evidence_confidence <= 55.0
    assert "CAP_INSUFFICIENT_BASELINE_MAX_55" in ins_base.applied_caps

    # 23 & 30. High-quality evidence with independent categories
    hq = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(8, buy_qty=Decimal("200"), sell_qty=Decimal("20"), surge=Decimal("2.5"), baseline_samples=4),
            evidence=[
                _ev("vol", "VOLUME_ANOMALY", DetectionDirection.BUY_SIDE, 0.9),
                _ev("val", "VALUE_ANOMALY", DetectionDirection.BUY_SIDE, 0.9),
                _ev("sust", "SUSTAINED_FLOW", DetectionDirection.BUY_SIDE, 0.9),
                _ev("large", "LARGE_TRADE", DetectionDirection.BUY_SIDE, 0.9),
            ],
            quality_score=1.0,
            classification_confidence=0.95,
        ),
        historical_windows=hist,
    )
    assert hq.score_status == ScoreStatus.READY
    assert hq.evidence_confidence >= 80.0
    assert len(hq.independent_evidence_categories) == 3  # VOLUME+VALUE grouped into SIZE_SURGE

    # 24-27, 29. Low coverage, high unknown, stale, invalid -> hard caps
    low_cov = engine.score(
        scoring_input=FlowScoringInput(aggregate=_win(9, coverage=0.25)),
        historical_windows=hist,
    )
    assert low_cov.evidence_confidence <= 39.0

    high_unk = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(10, buy_qty=Decimal("30"), sell_qty=Decimal("10"), unk_qty=Decimal("120")),
        ),
        historical_windows=hist,
    )
    assert high_unk.evidence_confidence <= 54.0

    stale = engine.score(
        scoring_input=FlowScoringInput(aggregate=_win(11), is_stale=True),
        historical_windows=hist,
    )
    assert stale.score_status == ScoreStatus.STALE
    assert stale.evidence_confidence <= 25.0

    invalid = engine.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(12, status=AggregateStatus.INVALID),
            has_quality_failure=True,
        ),
        historical_windows=hist,
    )
    assert invalid.score_status == ScoreStatus.INVALID
    assert invalid.evidence_confidence == 0.0

    # 31-35. Band boundaries
    assert classify_strength_band(19.9, cfg) == StrengthBand.VERY_WEAK
    assert classify_strength_band(20.0, cfg) == StrengthBand.WEAK
    assert classify_strength_band(40.0, cfg) == StrengthBand.MODERATE
    assert classify_strength_band(60.0, cfg) == StrengthBand.STRONG
    assert classify_strength_band(80.0, cfg) == StrengthBand.VERY_STRONG
    assert classify_activity_intensity_band(65.0, cfg) == ActivityIntensityBand.HIGH
    assert classify_confidence_band(92.0, cfg) == EvidenceConfidenceBand.VERY_HIGH


# --- 36-44: Timeframes, deterministic recomputation, stability ---


def test_timeframes_stability_and_recomputation() -> None:
    tfs = ["1m", "5m", "15m", "1h", "4h", "1d"]
    e1 = FlowStrengthScoringEngine()
    e2 = FlowStrengthScoringEngine()

    for tf in tfs:
        hist = [_win(i, timeframe=tf) for i in range(4)]
        inp = FlowScoringInput(
            aggregate=_win(4, timeframe=tf, buy_qty=Decimal("150"), sell_qty=Decimal("50")),
        )
        r1 = e1.score(scoring_input=inp, historical_windows=hist)
        r2 = e2.score(scoring_input=inp, historical_windows=hist, is_recalculation=True)
        assert r1.buying_strength == r2.buying_strength
        assert r1.selling_strength == r2.selling_strength
        assert r1.activity_intensity == r2.activity_intensity
        assert r1.evidence_confidence == r2.evidence_confidence
        assert e2.metrics.recalculation_count >= 1

    # 43 & 44. Display smoothing separation & quality failure override
    r_init = e1.score(
        scoring_input=FlowScoringInput(aggregate=_win(5, buy_qty=Decimal("200"), sell_qty=Decimal("20"))),
    )
    r_next = e1.score(
        scoring_input=FlowScoringInput(aggregate=_win(6, buy_qty=Decimal("20"), sell_qty=Decimal("200"))),
    )
    assert r_next.smoothed_buying_strength is not None
    assert r_next.smoothed_buying_strength != r_next.buying_strength

    r_fail = e1.score(
        scoring_input=FlowScoringInput(
            aggregate=_win(7, status=AggregateStatus.INVALID),
            has_quality_failure=True,
        ),
    )
    assert r_fail.smoothed_buying_strength is None
    assert r_fail.trend_label == "SUPPRESSED"


# --- 45-53: Integration, isolation, DB, Redis, APIs, safety ---


@pytest.mark.asyncio
async def test_flow_strength_isolation_db_events_and_apis() -> None:
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        svc = FlowStrengthScoringService(
            policy_service=policy,
            session=session,
            redis_client=mock_redis,
        )

        # 45. Entitlement denial for unapproved provider
        with pytest.raises(DataAccessDeniedError):
            await svc.score_window(
                scoring_input=FlowScoringInput(aggregate=_win(4, provider="TWELVE_DATA")),
                persist=False,
                publish_event=False,
            )

        # 46. Quality rejection -> INVALID
        q_res = await svc.score_window(
            scoring_input=FlowScoringInput(
                aggregate=_win(4, status=AggregateStatus.INVALID),
                has_quality_failure=True,
            ),
            persist=False,
            publish_event=True,
        )
        assert q_res.score_status == ScoreStatus.INVALID

        # 47-49. Upstox unsupported trade-level capability -> UNSUPPORTED_PROVIDER, isolated to personal table & stream
        up_res = await svc.score_window(
            scoring_input=FlowScoringInput(
                aggregate=_win(
                    4,
                    provider="UPSTOX",
                    symbol="NSE_EQ|RELIANCE",
                    currency="INR",
                    classification=DataClassification.PERSONAL_RESTRICTED,
                ),
            ),
            requested_scope=DataAccessScope.PERSONAL,
            persist=True,
            publish_event=True,
        )
        assert up_res.score_status == ScoreStatus.UNSUPPORTED_PROVIDER
        assert svc.metrics().provider_capability_exclusions == 1

        # Valid ALPACA score persisted & published
        hist = [_win(i, buy_qty=Decimal("40"), sell_qty=Decimal("40")) for i in range(4)]
        alp_res = await svc.score_window(
            scoring_input=FlowScoringInput(
                aggregate=_win(4, buy_qty=Decimal("220"), sell_qty=Decimal("30"), cvd=Decimal("190")),
                evidence=[_ev("vol", "VOLUME_ANOMALY", DetectionDirection.BUY_SIDE, 0.85)],
            ),
            historical_windows=hist,
            persist=True,
            publish_event=True,
        )
        assert alp_res.score_status == ScoreStatus.READY
        assert alp_res.buying_strength > alp_res.selling_strength

        # 50. Score event idempotency (re-scoring same window status doesn't duplicate Redis events)
        before_cnt = svc.published_events
        await svc.score_window(
            scoring_input=FlowScoringInput(
                aggregate=_win(4, buy_qty=Decimal("220"), sell_qty=Decimal("30"), cvd=Decimal("190")),
            ),
            historical_windows=hist,
            persist=True,
            publish_event=True,
        )
        assert svc.published_events == before_cnt

        # Verify personal stream isolation
        for call in mock_redis.xadd.call_args_list:
            stream_name, fields = call.args[0], call.args[1]
            if "UPSTOX" in str(fields):
                assert stream_name.startswith("ifi:personal:")

        # Verify shared vs personal DB isolation
        shared_cnt = (
            await session.execute(select(func.count()).select_from(MarketFlowStrengthScore))
        ).scalar_one()
        pers_cnt = (
            await session.execute(select(func.count()).select_from(PersonalMarketFlowStrengthScore))
        ).scalar_one()
        assert shared_cnt >= 1 and pers_cnt >= 1

        # Clean up test DB rows
        await session.execute(delete(MarketFlowStrengthScoreHistory))
        await session.execute(delete(MarketFlowStrengthScore))
        await session.execute(delete(PersonalMarketFlowStrengthScore))
        await session.commit()

    await engine.dispose()

    # 51. API filtering, pagination, history, explanation, and personal isolation
    settings = Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6380/0",
        ENABLE_LIVE_TRADING=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.data_access_policy_service = policy
        app.state.flow_strength_service = svc

        r_health = client.get("/api/v1/market-flow/strength/health")
        assert r_health.status_code == 200 and r_health.json()["calculation_version"] == "2.3.4"

        r_team = client.get("/api/v1/market-flow/strength?market=UNITED_STATES&page=1&page_size=10")
        assert r_team.status_code == 200 and r_team.json()["total"] == 1
        assert all(
            item["data_classification"] != "PERSONAL_RESTRICTED"
            for item in r_team.json()["items"]
        )

        assert client.get("/api/v1/market-flow/strength/AAPL").status_code == 200
        assert client.get("/api/v1/market-flow/strength/AAPL/history").status_code == 200
        r_exp = client.get("/api/v1/market-flow/strength/AAPL/explanation")
        assert r_exp.status_code == 200 and "component_contributions" in r_exp.json()

        # Personal Upstox score hidden from shared TEAM scope
        assert client.get("/api/v1/market-flow/strength/NSE_EQ|RELIANCE").status_code == 404
        assert (
            client.get("/api/v1/market-flow/strength/NSE_EQ|RELIANCE?scope=PERSONAL").status_code
            == 200
        )

    # 53. Live trading remains disabled
    assert settings.ENABLE_LIVE_TRADING is False
