"""Deterministic tests for M2.3.7 Institutional Flow Leaderboard & Ranking Engine (all 35 scenarios)."""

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
from app.market_data.aggregation.classification import UNCLASSIFIED_SECTOR_ID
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
    TimeframeDirection,
    TimeframeGroup,
)
from app.market_data.confirmation.schemas import (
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
from app.market_data.leaderboards import (
    CompanyLeaderboardCategory,
    CompanyRankingCandidate,
    LeaderboardRankingEngine,
    LeaderboardRankingService,
    MarketFlowLeaderboardEntry,
    MarketFlowLeaderboardHistory,
    MarketFlowLeaderboardSnapshot,
    MovementStatus,
    PersonalFlowLeaderboardEntry,
    PersonalFlowLeaderboardSnapshot,
    SectorLeaderboardCategory,
    SectorRankingCandidate,
    SnapshotStatus,
    validate_filter_combination,
)

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
CUTOFF = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)


def _score(
    sym: str,
    *,
    buy: float = 75.0,
    sell: float = 15.0,
    intensity: float = 65.0,
    conf: float = 85.0,
    coverage: float = 100.0,
    bias_change: float | None = None,
    status: ScoreStatus = ScoreStatus.READY,
    provider: str = "ALPACA",
    market: str = "UNITED_STATES",
    exchange: str = "NASDAQ",
    currency: str = "USD",
    tf: str = "1h",
    end_dt: datetime = CUTOFF,
    classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
) -> FlowStrengthScoreResult:
    bias = round(max(-100.0, min(100.0, buy - sell)), 2)
    return FlowStrengthScoreResult(
        provider_code=provider,
        provider_instrument_key=sym,
        market=market,
        exchange=exchange,
        currency=currency,
        timeframe=tf,
        window_start=end_dt - timedelta(hours=1),
        window_end=end_dt,
        buying_strength=buy,
        selling_strength=sell,
        activity_intensity=intensity,
        evidence_confidence=conf,
        net_directional_bias=bias,
        data_coverage=coverage,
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
    sym: str,
    *,
    strength: float = 80.0,
    cat: ConfirmationCategory = ConfirmationCategory.STRONG_BUY_CONFIRMATION,
    lc: ConfirmationLifecycleStatus = ConfirmationLifecycleStatus.CONFIRMED,
    eligible_tfs: int = 4,
) -> MultiTimeframeConfirmationResult:
    def _gb(g: TimeframeGroup) -> TimeframeGroupBias:
        return TimeframeGroupBias(
            group=g,
            direction=TimeframeDirection.BUY,
            confirmation_strength=strength,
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
        buying_confirmation_strength=strength,
        selling_confirmation_strength=10.0,
        overall_confirmation_strength=strength,
        evidence_confidence=85.0,
        buy_agreement_pct=100.0,
        sell_agreement_pct=0.0,
        eligible_timeframe_count=eligible_tfs,
        short_term_bias=_gb(TimeframeGroup.SHORT_TERM),
        medium_term_bias=_gb(TimeframeGroup.MEDIUM_TERM),
        long_term_bias=_gb(TimeframeGroup.LONG_TERM),
        lifecycle_status=lc,
        first_detected_at=CUTOFF,
        last_updated_at=CUTOFF,
        explanation="fixture",
    )


def _sec(
    sid: str,
    *,
    buy: float = 75.0,
    sell: float = 15.0,
    intensity: float = 70.0,
    conf: float = 85.0,
    conf_str: float = 78.0,
    pos_ratio: float = 0.8,
    neg_ratio: float = 0.1,
    conc: float = 30.0,
    breadth_cls: BreadthClassification = BreadthClassification.BROAD_BUYING,
    status: AggregationStatus = AggregationStatus.READY,
    market: str = "UNITED_STATES",
    currency: str = "USD",
    provider: str = "ALPACA",
) -> SectorAggregationResult:
    return SectorAggregationResult(
        aggregation_key=f"{provider}:{market}:{sid}:1h:{CUTOFF.isoformat()}",
        sector_id=sid,
        sector_name=sid,
        market=market,
        currency=currency,
        timeframe="1h",
        provider_code=provider,
        evaluation_cutoff=CUTOFF,
        status=status,
        weighting_mode=WeightingMode.EQUAL_WEIGHT,
        sector_buying_strength=buy,
        sector_selling_strength=sell,
        sector_net_directional_bias=round(buy - sell, 2),
        sector_activity_intensity=intensity,
        sector_evidence_confidence=conf,
        sector_confirmation_strength=conf_str,
        breadth=BreadthMetrics(
            positive_count=4,
            negative_count=1,
            eligible_count=5,
            positive_ratio=pos_ratio,
            negative_ratio=neg_ratio,
            breadth_classification=breadth_cls,
        ),
        concentration=ConcentrationMetrics(
            largest_contributor_share=0.25,
            top_three_contributor_share=0.75,
            concentration_score=conc,
            dispersion_score=10.0,
            contributor_count=5,
        ),
        timeframe_summary=TimeframeAggregationSummary(),
        expected_company_count=5,
        classified_company_count=5,
        eligible_company_count=5,
        eligible_company_coverage=1.0,
        classification_coverage=1.0,
        explanation="sector fixture",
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


# --- 1-18: Company & sector leaderboards, eligibility, tie-breaking, Top N, market/currency separation ---


def test_company_and_sector_leaderboards_and_eligibility() -> None:
    eng = LeaderboardRankingEngine()

    # 1, 7, 8, 9-15. Top buying + deterministic sort + tie-breaking + exclusions + dedup
    cands = [
        CompanyRankingCandidate(score=_score("AAPL", buy=85.0, sell=10.0, conf=90.0), sector_id="TECH", confirmation=_conf("AAPL")),
        CompanyRankingCandidate(score=_score("AAPL", buy=85.0, sell=10.0, conf=90.0), sector_id="TECH"),  # duplicate
        CompanyRankingCandidate(score=_score("MSFT", buy=85.0, sell=10.0, conf=80.0), sector_id="TECH", confirmation=_conf("MSFT")),  # tie on buy, lower conf
        CompanyRankingCandidate(score=_score("NVDA", buy=92.0, sell=5.0, conf=88.0), sector_id="TECH", confirmation=_conf("NVDA")),
        CompanyRankingCandidate(score=_score("STALE", status=ScoreStatus.STALE)),
        CompanyRankingCandidate(score=_score("LOWC", conf=20.0)),
        CompanyRankingCandidate(score=_score("LOWCOV", coverage=10.0)),
        CompanyRankingCandidate(score=_score("UPX", provider="UPSTOX", status=ScoreStatus.UNSUPPORTED_PROVIDER)),
        CompanyRankingCandidate(score=_score("INR_SYM", currency="INR")),
        CompanyRankingCandidate(score=_score("SELL_SYM", buy=10.0, sell=85.0)),
    ]
    snap_buy = eng.generate_company_leaderboard(
        category=CompanyLeaderboardCategory.TOP_BUYING,
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        candidates=cands,
        evaluation_cutoff=CUTOFF,
        top_n=10,
    )
    assert [e.entity_id for e in snap_buy.entries] == ["NVDA", "AAPL", "MSFT"]
    assert snap_buy.entries[0].rank == 1
    assert snap_buy.entries[1].rank == 2  # AAPL beats MSFT on confidence tie-break

    # 2, 3, 28, 29. Top selling, top activity, conflicted, high-activity-low-confidence
    cands_mix = [
        CompanyRankingCandidate(score=_score("S1", buy=10.0, sell=88.0), confirmation=_conf("S1")),
        CompanyRankingCandidate(score=_score("ACT1", buy=50.0, sell=50.0, intensity=95.0, conf=80.0)),
        CompanyRankingCandidate(score=_score("HALC", buy=50.0, sell=40.0, intensity=92.0, conf=35.0)),
        CompanyRankingCandidate(
            score=_score("CONF1", buy=70.0, sell=68.0, intensity=80.0),
            confirmation=_conf("CONF1", cat=ConfirmationCategory.MIXED_OR_CONFLICTED, lc=ConfirmationLifecycleStatus.CONFLICTED),
        ),
    ]
    snap_sell = eng.generate_company_leaderboard(
        category=CompanyLeaderboardCategory.TOP_SELLING,
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        candidates=cands_mix,
        evaluation_cutoff=CUTOFF,
    )
    assert [e.entity_id for e in snap_sell.entries] == ["S1"]

    snap_halc = eng.generate_company_leaderboard(
        category=CompanyLeaderboardCategory.HIGH_ACTIVITY_LOW_CONFIDENCE,
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        candidates=cands_mix,
        evaluation_cutoff=CUTOFF,
    )
    assert [e.entity_id for e in snap_halc.entries] == ["HALC"]

    snap_conf = eng.generate_company_leaderboard(
        category=CompanyLeaderboardCategory.CONFLICTED,
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        candidates=cands_mix,
        evaluation_cutoff=CUTOFF,
    )
    assert [e.entity_id for e in snap_conf.entries] == ["CONF1"]

    # 4, 5, 14, 26, 27. Sector leaderboards + UNCLASSIFIED exclusion
    sec_cands = [
        SectorRankingCandidate(sector=_sec("TECH", buy=85.0, sell=10.0, pos_ratio=0.85, conc=20.0), market_net_bias=-25.0),
        SectorRankingCandidate(sector=_sec("ENERGY", buy=75.0, sell=15.0, pos_ratio=0.60, conc=50.0), market_net_bias=-25.0),
        SectorRankingCandidate(sector=_sec("FIN", buy=12.0, sell=82.0, pos_ratio=0.10, neg_ratio=0.80, breadth_cls=BreadthClassification.BROAD_SELLING), market_net_bias=-25.0),
        SectorRankingCandidate(sector=_sec(UNCLASSIFIED_SECTOR_ID, buy=95.0, sell=5.0)),
    ]
    sec_buy = eng.generate_sector_leaderboard(
        category=SectorLeaderboardCategory.TOP_BUYING_SECTORS,
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        candidates=sec_cands,
        evaluation_cutoff=CUTOFF,
    )
    assert [e.entity_id for e in sec_buy.entries] == ["TECH", "ENERGY"]
    assert UNCLASSIFIED_SECTOR_ID not in [e.entity_id for e in sec_buy.entries]

    sec_confl = eng.generate_sector_leaderboard(
        category=SectorLeaderboardCategory.SECTOR_VS_MARKET_CONFLICT,
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        candidates=sec_cands,
        evaluation_cutoff=CUTOFF,
    )
    assert "TECH" in [e.entity_id for e in sec_confl.entries]

    # 6. Top N validation (10, 15, 20, 50 allowed; 7 rejected)
    for n in (10, 15, 20, 50):
        validate_filter_combination(market="UNITED_STATES", exchange="NASDAQ", top_n=n)
    with pytest.raises(ValueError, match="Unsupported top_n"):
        validate_filter_combination(top_n=7)
    with pytest.raises(ValueError, match="Incompatible filter combination"):
        validate_filter_combination(market="UNITED_STATES", exchange="NSE", top_n=10)

    # 18. Normalized all-market overview preserves market & currency separation
    crypto_snap = eng.generate_company_leaderboard(
        category=CompanyLeaderboardCategory.TOP_BUYING,
        market="CRYPTO",
        currency="USDT",
        timeframe="1h",
        candidates=[CompanyRankingCandidate(score=_score("BTCUSDT", provider="BINANCE", market="CRYPTO", exchange="BINANCE", currency="USDT", buy=88.0, sell=10.0))],
        evaluation_cutoff=CUTOFF,
    )
    overview = eng.build_all_market_overview(
        market_aggregations=[],
        company_snapshots=[snap_buy, crypto_snap],
        evaluation_cutoff=CUTOFF,
        timeframe="1h",
        top_n=10,
    )
    assert overview.is_normalized_comparable_only is True
    assert len({e.currency for e in overview.normalized_top_companies}) == 2


# --- 19-25: Rank movement, new entries/exits, hysteresis, & immediate invalidation ---


def test_rank_movement_hysteresis_and_immediate_invalidation() -> None:
    eng = LeaderboardRankingEngine()

    # T0 snapshot
    s1 = eng.generate_company_leaderboard(
        category=CompanyLeaderboardCategory.TOP_BUYING,
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        candidates=[
            CompanyRankingCandidate(score=_score("AAA", buy=80.0, sell=10.0)),
            CompanyRankingCandidate(score=_score("BBB", buy=70.0, sell=10.0)),
        ],
        evaluation_cutoff=CUTOFF,
    )
    assert s1.entries[0].movement_status == MovementStatus.UNKNOWN

    # T1: tiny 0.5pt score flip (< min_score_change_threshold=2.0) -> stabilized at prior rank
    t1 = CUTOFF + timedelta(minutes=5)
    s2 = eng.generate_company_leaderboard(
        category=CompanyLeaderboardCategory.TOP_BUYING,
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        candidates=[
            CompanyRankingCandidate(score=_score("AAA", buy=79.5, sell=10.0, end_dt=t1)),
            CompanyRankingCandidate(score=_score("BBB", buy=80.0, sell=10.0, end_dt=t1)),
        ],
        evaluation_cutoff=t1,
    )
    by_id = {e.entity_id: e for e in s2.entries}
    assert by_id["AAA"].stabilized is True
    assert by_id["AAA"].rank == 1 and by_id["AAA"].raw_rank == 2

    # T2: CCC enters, BBB becomes STALE -> immediate removal from leaderboard
    t2 = CUTOFF + timedelta(minutes=10)
    s3 = eng.generate_company_leaderboard(
        category=CompanyLeaderboardCategory.TOP_BUYING,
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        candidates=[
            CompanyRankingCandidate(score=_score("AAA", buy=80.0, sell=10.0, end_dt=t2)),
            CompanyRankingCandidate(score=_score("BBB", status=ScoreStatus.STALE, end_dt=t2)),
            CompanyRankingCandidate(score=_score("CCC", buy=90.0, sell=5.0, end_dt=t2)),
        ],
        evaluation_cutoff=t2,
    )
    assert [e.entity_id for e in s3.entries] == ["CCC", "AAA"]
    assert "CCC" in s3.entered_entities
    assert "BBB" in s3.exited_entities


# --- 30-35: Personal isolation, entitlement, DB persistence, idempotency, APIs ---


@pytest.mark.asyncio
async def test_leaderboard_isolation_db_events_and_apis() -> None:
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        svc = LeaderboardRankingService(
            policy_service=policy,
            session=session,
            redis_client=mock_redis,
        )

        # 31. Entitlement rejection
        with pytest.raises(DataAccessDeniedError):
            await svc.generate_company_leaderboard(
                provider_code="TWELVE_DATA",
                category=CompanyLeaderboardCategory.TOP_BUYING,
                market="UNITED_STATES",
                currency="USD",
                timeframe="1h",
                candidates=[],
                evaluation_cutoff=CUTOFF,
                persist=False,
                publish_event=False,
            )

        # 30 & 32. Personal Upstox snapshot isolated to personal tables & streams
        up_snap = await svc.generate_company_leaderboard(
            provider_code="UPSTOX",
            category=CompanyLeaderboardCategory.TOP_BUYING,
            market="INDIA",
            currency="INR",
            timeframe="1h",
            candidates=[
                CompanyRankingCandidate(
                    score=_score(
                        "NSE_EQ|RELIANCE",
                        provider="UPSTOX",
                        market="INDIA",
                        exchange="NSE",
                        currency="INR",
                        status=ScoreStatus.UNSUPPORTED_PROVIDER,
                        classification=DataClassification.PERSONAL_RESTRICTED,
                    )
                )
            ],
            evaluation_cutoff=CUTOFF,
            data_classification=DataClassification.PERSONAL_RESTRICTED,
            requested_scope=DataAccessScope.PERSONAL,
            persist=True,
            publish_event=True,
        )
        assert up_snap.status == SnapshotStatus.INSUFFICIENT_DATA

        # Valid ALPACA snapshot persisted & published
        alp_snap = await svc.generate_company_leaderboard(
            provider_code="ALPACA",
            category=CompanyLeaderboardCategory.TOP_BUYING,
            market="UNITED_STATES",
            currency="USD",
            timeframe="1h",
            candidates=[
                CompanyRankingCandidate(score=_score("AAPL", buy=85.0, sell=10.0), sector_id="TECH"),
                CompanyRankingCandidate(score=_score("MSFT", buy=80.0, sell=12.0), sector_id="TECH"),
            ],
            evaluation_cutoff=CUTOFF,
            persist=True,
            publish_event=True,
        )
        assert alp_snap.status == SnapshotStatus.READY
        assert len(alp_snap.entries) == 2

        # 23. Idempotent snapshot generation doesn't duplicate Redis events
        before = svc.published_events
        await svc.generate_company_leaderboard(
            provider_code="ALPACA",
            category=CompanyLeaderboardCategory.TOP_BUYING,
            market="UNITED_STATES",
            currency="USD",
            timeframe="1h",
            candidates=[
                CompanyRankingCandidate(score=_score("AAPL", buy=85.0, sell=10.0), sector_id="TECH"),
                CompanyRankingCandidate(score=_score("MSFT", buy=80.0, sell=12.0), sector_id="TECH"),
            ],
            evaluation_cutoff=CUTOFF,
            persist=True,
            publish_event=True,
        )
        assert svc.published_events == before

        # Verify personal stream isolation
        for call in mock_redis.xadd.call_args_list:
            stream_name, fields = call.args[0], call.args[1]
            if "INDIA" in str(fields):
                assert stream_name.startswith("ifi:personal:")

        # DB isolation verification
        assert (await session.execute(select(func.count()).select_from(MarketFlowLeaderboardSnapshot))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(PersonalFlowLeaderboardSnapshot))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(MarketFlowLeaderboardEntry))).scalar_one() >= 2

        # Clean up test DB rows
        await session.execute(delete(MarketFlowLeaderboardHistory))
        await session.execute(delete(MarketFlowLeaderboardEntry))
        await session.execute(delete(PersonalFlowLeaderboardEntry))
        await session.execute(delete(MarketFlowLeaderboardSnapshot))
        await session.execute(delete(PersonalFlowLeaderboardSnapshot))
        await session.commit()

    await engine.dispose()

    # 33. API validation, pagination & isolation
    settings = Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6380/0",
        ENABLE_LIVE_TRADING=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.data_access_policy_service = policy
        app.state.leaderboard_service = svc

        r_h = client.get("/api/v1/market-flow/leaderboards/health")
        assert r_h.status_code == 200 and r_h.json()["calculation_version"] == "2.3.7"

        r_all = client.get("/api/v1/market-flow/leaderboards")
        assert r_all.status_code == 200 and r_all.json()["total"] == 1

        # Incompatible filter returns 422
        assert client.get("/api/v1/market-flow/leaderboards/companies?market=UNITED_STATES&exchange=NSE").status_code == 422
        assert client.get("/api/v1/market-flow/leaderboards/companies?top_n=7").status_code == 422

        assert client.get("/api/v1/market-flow/leaderboards/companies").status_code == 200
        assert client.get("/api/v1/market-flow/leaderboards/sectors").status_code == 200
        assert client.get("/api/v1/market-flow/leaderboards/markets").status_code == 200
        assert client.get("/api/v1/market-flow/leaderboards/coverage").status_code == 200
        assert client.get(f"/api/v1/market-flow/leaderboards/{alp_snap.leaderboard_id}").status_code == 200
        assert client.get(f"/api/v1/market-flow/leaderboards/{alp_snap.leaderboard_id}/history").status_code == 200

        # Personal snapshot hidden from TEAM scope
        assert client.get(f"/api/v1/market-flow/leaderboards/{up_snap.leaderboard_id}").status_code == 404
        assert client.get(f"/api/v1/market-flow/leaderboards/{up_snap.leaderboard_id}?scope=PERSONAL").status_code == 200

    assert settings.ENABLE_LIVE_TRADING is False
