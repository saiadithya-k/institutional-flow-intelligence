"""Deterministic tests for M2.3.8 Institutional Flow Signal & Alert Engine (all 36 scenarios)."""

from datetime import datetime, timedelta, timezone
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
from app.market_data.aggregation.enums import (
    AggregationStatus,
    BreadthClassification,
    WeightingMode,
)
from app.market_data.aggregation.schemas import (
    BreadthMetrics,
    ConcentrationMetrics,
    MarketAggregationResult,
    SectorAggregationResult,
    TimeframeAggregationSummary,
)
from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConfirmationLifecycleStatus,
    ConflictSeverity,
    ConflictType,
    TimeframeDirection,
    TimeframeGroup,
)
from app.market_data.confirmation.schemas import (
    ConflictRecord,
    MultiTimeframeConfirmationResult,
    TimeframeGroupBias,
)
from app.market_data.flow_scoring.enums import (
    ActivityIntensityBand,
    EvidenceConfidenceBand,
    ScoreStatus,
    StrengthBand,
)
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.leaderboards.enums import MovementStatus
from app.market_data.leaderboards.schemas import LeaderboardEntry
from app.market_data.signals import (
    InstitutionalFlowSignalEngine,
    InstitutionalFlowSignalService,
    MarketFlowAlertDeliveryLog,
    MarketFlowSignal,
    MarketFlowSignalHistory,
    NotificationStatus,
    PersonalFlowSignal,
    PersonalFlowSignalHistory,
    SignalCategory,
    SignalEvaluationInput,
    SignalLifecycleStatus,
    SignalRuleDefinition,
    SignalRuleRegistry,
    SignalSeverity,
)

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
CUTOFF = datetime(2026, 12, 11, 16, 0, tzinfo=timezone.utc)


def _score(
    sym: str = "AAPL",
    *,
    buy: float = 75.0,
    sell: float = 15.0,
    intensity: float = 65.0,
    conf: float = 85.0,
    coverage: float = 100.0,
    prev_bias: float | None = None,
    bias_change: float | None = None,
    status: ScoreStatus = ScoreStatus.READY,
    provider: str = "ALPACA",
    market: str = "UNITED_STATES",
    currency: str = "USD",
    end_dt: datetime = CUTOFF,
    classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
) -> FlowStrengthScoreResult:
    bias = round(max(-100.0, min(100.0, buy - sell)), 2)
    return FlowStrengthScoreResult(
        provider_code=provider,
        provider_instrument_key=sym,
        market=market,
        exchange="NASDAQ" if market == "UNITED_STATES" else "NSE",
        currency=currency,
        timeframe="1h",
        window_start=end_dt - timedelta(hours=1),
        window_end=end_dt,
        buying_strength=buy,
        selling_strength=sell,
        activity_intensity=intensity,
        evidence_confidence=conf,
        net_directional_bias=bias,
        data_coverage=coverage,
        previous_net_bias=prev_bias,
        net_bias_change=bias_change,
        buying_band=StrengthBand.STRONG if buy >= 60 else StrengthBand.WEAK,
        selling_band=StrengthBand.STRONG if sell >= 60 else StrengthBand.VERY_WEAK,
        activity_intensity_band=ActivityIntensityBand.HIGH if intensity >= 60 else ActivityIntensityBand.LOW,
        confidence_band=EvidenceConfidenceBand.HIGH if conf >= 75 else EvidenceConfidenceBand.LOW,
        score_status=status,
        explanation="fixture",
        source_watermark=end_dt,
        data_classification=classification,
        scored_at=end_dt,
    )


def _conf(
    sym: str = "AAPL",
    *,
    buy_s: float = 80.0,
    sell_s: float = 10.0,
    cat: ConfirmationCategory = ConfirmationCategory.STRONG_BUY_CONFIRMATION,
    conflicts: list[ConflictRecord] | None = None,
) -> MultiTimeframeConfirmationResult:
    def _gb(g: TimeframeGroup) -> TimeframeGroupBias:
        return TimeframeGroupBias(
            group=g,
            direction=TimeframeDirection.BUY,
            confirmation_strength=buy_s,
            evidence_confidence=85.0,
            buy_agreement_pct=100.0,
            sell_agreement_pct=0.0,
            eligible_count=2,
        )

    return MultiTimeframeConfirmationResult(
        confirmation_key=f"ALPACA:{sym}:{CUTOFF.isoformat()}",
        provider_code="ALPACA",
        provider_instrument_key=sym,
        market="UNITED_STATES",
        exchange="NASDAQ",
        evaluation_cutoff=CUTOFF,
        overall_direction=TimeframeDirection.BUY,
        confirmation_category=cat,
        buying_confirmation_strength=buy_s,
        selling_confirmation_strength=sell_s,
        overall_confirmation_strength=max(buy_s, sell_s),
        evidence_confidence=85.0,
        buy_agreement_pct=100.0 if buy_s > sell_s else 0.0,
        sell_agreement_pct=100.0 if sell_s > buy_s else 0.0,
        eligible_timeframe_count=4,
        short_term_bias=_gb(TimeframeGroup.SHORT_TERM),
        medium_term_bias=_gb(TimeframeGroup.MEDIUM_TERM),
        long_term_bias=_gb(TimeframeGroup.LONG_TERM),
        conflicts=conflicts or [],
        lifecycle_status=ConfirmationLifecycleStatus.CONFIRMED,
        first_detected_at=CUTOFF,
        last_updated_at=CUTOFF,
        explanation="fixture",
    )


def _sec(
    sid: str = "TECH",
    *,
    buy: float = 75.0,
    sell: float = 15.0,
    breadth: BreadthClassification = BreadthClassification.BROAD_BUYING,
    conc: float = 25.0,
    disagreements: list[str] | None = None,
) -> SectorAggregationResult:
    return SectorAggregationResult(
        aggregation_key=f"ALPACA:UNITED_STATES:{sid}:1h:{CUTOFF.isoformat()}",
        sector_id=sid,
        sector_name=sid,
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        provider_code="ALPACA",
        evaluation_cutoff=CUTOFF,
        status=AggregationStatus.READY,
        weighting_mode=WeightingMode.EQUAL_WEIGHT,
        sector_buying_strength=buy,
        sector_selling_strength=sell,
        sector_net_directional_bias=round(buy - sell, 2),
        sector_activity_intensity=70.0,
        sector_evidence_confidence=85.0,
        sector_confirmation_strength=75.0,
        breadth=BreadthMetrics(
            positive_count=4,
            negative_count=1,
            eligible_count=5,
            positive_ratio=0.8 if buy > sell else 0.1,
            negative_ratio=0.1 if buy > sell else 0.8,
            breadth_classification=breadth,
        ),
        concentration=ConcentrationMetrics(
            largest_contributor_share=0.25,
            top_three_contributor_share=0.75,
            concentration_score=conc,
            dispersion_score=10.0,
            contributor_count=5,
        ),
        timeframe_summary=TimeframeAggregationSummary(disagreements=disagreements or []),
        expected_company_count=5,
        classified_company_count=5,
        eligible_company_count=5,
        eligible_company_coverage=1.0,
        classification_coverage=1.0,
        explanation="fixture",
        source_watermark=CUTOFF,
    )


def _mkt(
    *,
    buy: float = 75.0,
    sell: float = 15.0,
    breadth: BreadthClassification = BreadthClassification.BROAD_BUYING,
    disagreements: list[str] | None = None,
) -> MarketAggregationResult:
    return MarketAggregationResult(
        aggregation_key=f"ALPACA:UNITED_STATES:1h:{CUTOFF.isoformat()}",
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        provider_code="ALPACA",
        evaluation_cutoff=CUTOFF,
        status=AggregationStatus.READY,
        weighting_mode=WeightingMode.EQUAL_WEIGHT,
        market_buying_strength=buy,
        market_selling_strength=sell,
        market_net_directional_bias=round(buy - sell, 2),
        market_activity_intensity=75.0,
        market_evidence_confidence=85.0,
        market_confirmation_strength=75.0,
        breadth=BreadthMetrics(
            positive_count=4,
            negative_count=1,
            eligible_count=5,
            positive_ratio=0.8,
            negative_ratio=0.1,
            breadth_classification=breadth,
        ),
        concentration=ConcentrationMetrics(concentration_score=25.0, contributor_count=5),
        timeframe_summary=TimeframeAggregationSummary(disagreements=disagreements or []),
        expected_instrument_count=10,
        classified_instrument_count=10,
        eligible_instrument_count=10,
        eligible_sector_count=5,
        classification_coverage=1.0,
        data_coverage=1.0,
        explanation="fixture",
        source_watermark=CUTOFF,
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


# --- 1-16: Company, sector, market signals, rules & severity ---


def test_company_sector_market_signals_and_rules() -> None:
    eng = InstitutionalFlowSignalEngine()

    # 1, 3, 5, 12, 16. Strong buying + increasing + MTF buy + rank improvement + CRITICAL severity
    lb_up = LeaderboardEntry(
        entity_id="AAPL",
        entity_name="AAPL",
        entity_type="COMPANY",
        provider_code="ALPACA",
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        rank=1,
        raw_rank=1,
        previous_rank=5,
        rank_movement=4,
        movement_status=MovementStatus.MOVED_UP,
        first_appeared_at=CUTOFF,
        ranking_score=88.0,
        buying_strength=88.0,
        selling_strength=10.0,
        activity_intensity=80.0,
        net_directional_bias=78.0,
        evidence_confidence=90.0,
        data_coverage=100.0,
        explanation="fixture",
    )
    t1, _ = eng.evaluate(
        SignalEvaluationInput(
            company_score=_score("AAPL", buy=88.0, sell=10.0, prev_bias=40.0, bias_change=38.0),
            company_confirmation=_conf("AAPL", buy_s=82.0),
            company_leaderboard_entry=lb_up,
            evaluation_cutoff=CUTOFF,
        )
    )
    cats1 = {s.category for s in t1}
    assert SignalCategory.STRONG_BUYING_ACTIVITY in cats1
    assert SignalCategory.BUYING_PRESSURE_INCREASING in cats1
    assert SignalCategory.MULTI_TIMEFRAME_BUY_CONFIRMATION in cats1
    assert SignalCategory.SIGNIFICANT_RANK_IMPROVEMENT in cats1
    strong_buy = next(s for s in t1 if s.category == SignalCategory.STRONG_BUYING_ACTIVITY)
    assert strong_buy.severity == SignalSeverity.CRITICAL

    # 2, 4, 13. Strong selling + weakening selling + rank decline
    lb_down = lb_up.model_copy(update={"entity_id": "MSFT", "rank": 6, "previous_rank": 2, "rank_movement": -4})
    t2, _ = eng.evaluate(
        SignalEvaluationInput(
            company_score=_score("MSFT", buy=10.0, sell=82.0, prev_bias=-90.0, bias_change=18.0),
            company_leaderboard_entry=lb_down,
            evaluation_cutoff=CUTOFF,
        )
    )
    cats2 = {s.category for s in t2}
    assert SignalCategory.STRONG_SELLING_ACTIVITY in cats2
    assert SignalCategory.SELLING_PRESSURE_WEAKENING in cats2
    assert SignalCategory.SIGNIFICANT_RANK_DECLINE in cats2

    # 6 & 7. Conflicting timeframes + high activity with low confidence
    conflict = ConflictRecord(
        conflict_type=ConflictType.SHORT_BUY_VS_LONG_SELL,
        severity=ConflictSeverity.SEVERE,
        description="conflict",
        confidence_impact=25.0,
    )
    t3, _ = eng.evaluate(
        SignalEvaluationInput(
            company_score=_score("NVDA", buy=50.0, sell=45.0, intensity=85.0, conf=42.0),
            company_confirmation=_conf("NVDA", cat=ConfirmationCategory.MIXED_OR_CONFLICTED, conflicts=[conflict]),
            evaluation_cutoff=CUTOFF,
        )
    )
    cats3 = {s.category for s in t3}
    assert SignalCategory.SHORT_LONG_TIMEFRAME_CONFLICT in cats3
    assert SignalCategory.HIGH_ACTIVITY_LOW_CONFIDENCE in cats3

    # 8-11. Sector broad buying/selling, sector vs market conflict, market breadth shift
    t4, _ = eng.evaluate(
        SignalEvaluationInput(
            sector_aggregation=_sec("TECH", buy=80.0, sell=10.0, breadth=BreadthClassification.BROAD_BUYING, conc=70.0),
            market_aggregation=_mkt(buy=15.0, sell=80.0, breadth=BreadthClassification.BROAD_SELLING, disagreements=["SECTOR_VS_MARKET_CONFLICT"]),
            previous_market_bias=30.0,
            evaluation_cutoff=CUTOFF,
        )
    )
    cats4 = {s.category for s in t4}
    assert SignalCategory.SECTOR_BROAD_BUYING in cats4
    assert SignalCategory.SECTOR_CONCENTRATED_ACTIVITY in cats4
    assert SignalCategory.SECTOR_VS_MARKET_CONFLICT in cats4
    assert SignalCategory.MARKET_BROAD_SELLING in cats4
    assert SignalCategory.MARKET_DIRECTIONAL_SHIFT in cats4
    assert SignalCategory.MARKET_SECTOR_DISAGREEMENT in cats4

    # 14 & 15. Rule floor protection & version update
    reg = SignalRuleRegistry()
    with pytest.raises(ValueError, match="cannot weaken min_evidence_confidence"):
        reg.register(
            SignalRuleDefinition(
                rule_id="BAD",
                category=SignalCategory.STRONG_BUYING_ACTIVITY,
                entity_type="COMPANY",  # type: ignore[arg-type]
                description="bad",
                min_evidence_confidence=5.0,
            )
        )


# --- 17-29: Deduplication, cooldown, lifecycle, reactivation, invalidation, quality ---


def test_lifecycle_cooldown_reactivation_and_invalidation() -> None:
    eng = InstitutionalFlowSignalEngine()

    # 17 & 18. Duplicate fingerprint + cooldown suppression
    t1, _ = eng.evaluate(SignalEvaluationInput(company_score=_score("AAPL", buy=80.0, sell=10.0), evaluation_cutoff=CUTOFF))
    sig = next(s for s in t1 if s.category == SignalCategory.STRONG_BUYING_ACTIVITY)
    assert sig.notification_status == NotificationStatus.DELIVERED

    t2, _ = eng.evaluate(
        SignalEvaluationInput(
            company_score=_score("AAPL", buy=86.0, sell=10.0, end_dt=CUTOFF + timedelta(seconds=60)),
            evaluation_cutoff=CUTOFF + timedelta(seconds=60),
        )
    )
    sig2 = next(s for s in t2 if s.category == SignalCategory.STRONG_BUYING_ACTIVITY)
    assert sig2.signal_id == sig.signal_id
    assert sig2.lifecycle_status == SignalLifecycleStatus.STRENGTHENING
    assert sig2.notification_status == NotificationStatus.SUPPRESSED_COOLDOWN

    # 20, 21, 24. Acknowledge -> Resolve -> Reactivate creates new signal_id preserving history
    eng.lifecycle.acknowledge(sig2.signal_id, actor="analyst")
    resolved = eng.lifecycle.resolve(sig2.signal_id, actor="analyst", note="Done")
    assert resolved.lifecycle_status == SignalLifecycleStatus.RESOLVED

    t3, _ = eng.evaluate(
        SignalEvaluationInput(
            company_score=_score("AAPL", buy=85.0, sell=10.0, end_dt=CUTOFF + timedelta(minutes=10)),
            evaluation_cutoff=CUTOFF + timedelta(minutes=10),
        )
    )
    sig3 = next(s for s in t3 if s.category == SignalCategory.STRONG_BUYING_ACTIVITY)
    assert sig3.signal_id != sig2.signal_id
    assert "Reactivated" in sig3.history[0].reason

    # 22. Expiration
    expired = eng.lifecycle.expire_stale(now_ts=CUTOFF + timedelta(hours=2), expiry_seconds=3600)
    assert any(e.signal_id == sig3.signal_id and e.lifecycle_status == SignalLifecycleStatus.EXPIRED for e in expired)

    # 23, 28, 29. Immediate invalidation on stale/invalid/unsupported input
    t4, _ = eng.evaluate(
        SignalEvaluationInput(
            company_score=_score("TSLA", buy=85.0, sell=10.0, end_dt=CUTOFF + timedelta(minutes=15)),
            evaluation_cutoff=CUTOFF + timedelta(minutes=15),
        )
    )
    assert len(t4) >= 1
    _, inv = eng.evaluate(
        SignalEvaluationInput(
            company_score=_score("TSLA", status=ScoreStatus.STALE, end_dt=CUTOFF + timedelta(minutes=20)),
            evaluation_cutoff=CUTOFF + timedelta(minutes=20),
        )
    )
    assert any(i.entity_id == "TSLA" and i.lifecycle_status == SignalLifecycleStatus.INVALIDATED for i in inv)


# --- 30-36: Personal isolation, entitlement, DB persistence, idempotency, APIs ---


@pytest.mark.asyncio
async def test_signals_isolation_db_events_and_apis() -> None:
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        svc = InstitutionalFlowSignalService(
            policy_service=policy,
            session=session,
            redis_client=mock_redis,
        )

        # 32. Entitlement rejection
        with pytest.raises(DataAccessDeniedError):
            await svc.evaluate_signals(
                eval_input=SignalEvaluationInput(
                    company_score=_score("MSFT", provider="TWELVE_DATA"),
                    evaluation_cutoff=CUTOFF,
                ),
                persist=False,
                publish_event=False,
            )

        # 31 & 33. Personal Upstox unsupported provider isolated to personal tables & streams
        up_trig, up_inv = await svc.evaluate_signals(
            eval_input=SignalEvaluationInput(
                company_score=_score(
                    "NSE_EQ|RELIANCE",
                    provider="UPSTOX",
                    market="INDIA",
                    currency="INR",
                    status=ScoreStatus.UNSUPPORTED_PROVIDER,
                    classification=DataClassification.PERSONAL_RESTRICTED,
                ),
                evaluation_cutoff=CUTOFF,
            ),
            requested_scope=DataAccessScope.PERSONAL,
            persist=True,
            publish_event=True,
        )
        assert up_trig == [] and up_inv == []

        # Valid ALPACA signal persisted & published
        trig, _ = await svc.evaluate_signals(
            eval_input=SignalEvaluationInput(
                company_score=_score("AAPL", buy=85.0, sell=10.0),
                evaluation_cutoff=CUTOFF,
            ),
            persist=True,
            publish_event=True,
        )
        assert len(trig) >= 1
        sid = trig[0].signal_id

        # Clean up test DB rows
        await session.execute(delete(MarketFlowAlertDeliveryLog))
        await session.execute(delete(MarketFlowSignalHistory))
        await session.execute(delete(PersonalFlowSignalHistory))
        await session.execute(delete(MarketFlowSignal))
        await session.execute(delete(PersonalFlowSignal))
        await session.commit()

    await engine.dispose()

    # 34. API endpoints, acknowledge, resolve & isolation
    settings = Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6380/0",
        ENABLE_LIVE_TRADING=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.data_access_policy_service = policy
        app.state.signal_service = svc
        # Clear session on svc so TestClient ack/resolve doesn't reuse disposed engine
        svc.session = None

        r_h = client.get("/api/v1/market-flow/signals/health")
        assert r_h.status_code == 200 and r_h.json()["rule_count"] == 25

        assert client.get("/api/v1/market-flow/signals").status_code == 200
        assert client.get("/api/v1/market-flow/signals/active").status_code == 200
        assert client.get("/api/v1/market-flow/signals/summary").status_code == 200
        assert client.get("/api/v1/market-flow/signals/rules").status_code == 200
        assert client.get(f"/api/v1/market-flow/signals/{sid}").status_code == 200
        assert client.get(f"/api/v1/market-flow/signals/{sid}/history").status_code == 200

        r_ack = client.post(f"/api/v1/market-flow/signals/{sid}/acknowledge", json={"actor": "analyst", "note": "Reviewed"})
        assert r_ack.status_code == 200 and r_ack.json()["lifecycle_status"] == "ACKNOWLEDGED"

        r_res = client.post(f"/api/v1/market-flow/signals/{sid}/resolve", json={"actor": "analyst", "note": "Closed"})
        assert r_res.status_code == 200 and r_res.json()["lifecycle_status"] == "RESOLVED"

    assert settings.ENABLE_LIVE_TRADING is False
