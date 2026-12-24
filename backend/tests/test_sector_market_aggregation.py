"""Deterministic tests for M2.3.6 Sector & Market Aggregation Engine (30+ scenarios)."""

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
from app.market_data.aggregation import (
    AggregationStatus,
    BreadthClassification,
    CompanyFlowInput,
    EntityDirection,
    ExclusionReason,
    MarketAggregationHistory,
    MarketMarketAggregation,
    MarketSectorAggregation,
    PersonalMarketAggregation,
    PersonalSectorAggregation,
    SectorClassificationRecord,
    SectorClassificationRegistry,
    SectorMarketAggregationEngine,
    SectorMarketAggregationService,
    WeightingMode,
    compute_capped_weights,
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

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
CUTOFF = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)


def _score(
    sym: str,
    *,
    buy: float = 75.0,
    sell: float = 15.0,
    intensity: float = 65.0,
    conf: float = 85.0,
    status: ScoreStatus = ScoreStatus.READY,
    provider: str = "ALPACA",
    market: str = "UNITED_STATES",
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
        exchange="NASDAQ" if market == "UNITED_STATES" else "NSE",
        currency=currency,
        timeframe=tf,
        window_start=end_dt - timedelta(hours=1),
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
        explanation="fixture",
        source_watermark=end_dt,
        data_classification=classification,
        scored_at=end_dt,
    )


def _conf(
    sym: str,
    *,
    st: TimeframeDirection = TimeframeDirection.BUY,
    mt: TimeframeDirection = TimeframeDirection.BUY,
    lt: TimeframeDirection = TimeframeDirection.BUY,
    strength: float = 75.0,
) -> MultiTimeframeConfirmationResult:
    def _gb(g: TimeframeGroup, d: TimeframeDirection) -> TimeframeGroupBias:
        return TimeframeGroupBias(
            group=g,
            direction=d,
            confirmation_strength=strength,
            evidence_confidence=85.0,
            buy_agreement_pct=100.0 if d == TimeframeDirection.BUY else 0.0,
            sell_agreement_pct=100.0 if d == TimeframeDirection.SELL else 0.0,
            eligible_count=2,
        )

    return MultiTimeframeConfirmationResult(
        confirmation_key=f"ALPACA:{sym}:{CUTOFF.isoformat()}",
        provider_code="ALPACA",
        provider_instrument_key=sym,
        market="UNITED_STATES",
        exchange="NASDAQ",
        evaluation_cutoff=CUTOFF,
        overall_direction=st,
        confirmation_category=ConfirmationCategory.STRONG_BUY_CONFIRMATION,
        buying_confirmation_strength=strength,
        selling_confirmation_strength=10.0,
        overall_confirmation_strength=strength,
        evidence_confidence=85.0,
        buy_agreement_pct=100.0,
        sell_agreement_pct=0.0,
        eligible_timeframe_count=6,
        short_term_bias=_gb(TimeframeGroup.SHORT_TERM, st),
        medium_term_bias=_gb(TimeframeGroup.MEDIUM_TERM, mt),
        long_term_bias=_gb(TimeframeGroup.LONG_TERM, lt),
        lifecycle_status=ConfirmationLifecycleStatus.CONFIRMED,
        first_detected_at=CUTOFF,
        last_updated_at=CUTOFF,
        explanation="fixture",
    )


def _inp(
    sym: str,
    *,
    buy: float = 75.0,
    sell: float = 15.0,
    intensity: float = 65.0,
    conf: float = 85.0,
    status: ScoreStatus = ScoreStatus.READY,
    provider: str = "ALPACA",
    market: str = "UNITED_STATES",
    currency: str = "USD",
    tf: str = "1h",
    end_dt: datetime = CUTOFF,
    market_cap: float | None = None,
    with_score: bool = True,
    mtf_conf: MultiTimeframeConfirmationResult | None = None,
    classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
) -> CompanyFlowInput:
    return CompanyFlowInput(
        score=(
            _score(
                sym,
                buy=buy,
                sell=sell,
                intensity=intensity,
                conf=conf,
                status=status,
                provider=provider,
                market=market,
                currency=currency,
                tf=tf,
                end_dt=end_dt,
                classification=classification,
            )
            if with_score
            else None
        ),
        confirmation=mtf_conf,
        provider_instrument_key=sym,
        provider_code=provider,
        market=market,
        currency=currency,
        timeframe=tf,
        market_cap=market_cap,
        data_classification=classification,
    )


def _cls(
    sym: str,
    sector_id: str,
    sector_name: str,
    *,
    market: str = "UNITED_STATES",
    eff_from: datetime = CUTOFF - timedelta(days=30),
    eff_to: datetime | None = None,
) -> SectorClassificationRecord:
    return SectorClassificationRecord(
        provider_instrument_key=sym,
        market=market,
        sector_id=sector_id,
        sector_name=sector_name,
        classification_source="SEC_SIC",
        effective_from=eff_from,
        effective_to=eff_to,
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


# --- 1-8: Sector classification, weighting caps, & sector scenarios ---


def test_sector_classification_and_weighting_scenarios() -> None:
    reg = SectorClassificationRegistry()
    reg.register(_cls("AAPL", "TECH", "Technology"))
    reg.register(_cls("MSFT", "TECH", "Technology"))
    reg.register(_cls("NVDA", "TECH", "Technology"))
    reg.register(_cls("JPM", "FIN", "Financials"))
    reg.register(_cls("BAC", "FIN", "Financials"))

    # 7. Conflicting active classification rejected
    with pytest.raises(ValueError, match="Conflicting active sector classification"):
        reg.register(_cls("AAPL", "CONS", "Consumer"))

    # 8. Effective-date classification change preserves historical lookup
    reg_hist = SectorClassificationRegistry()
    t_split = CUTOFF - timedelta(days=5)
    reg_hist.register(_cls("XYZ", "OLD_SEC", "Old Sector", eff_from=CUTOFF - timedelta(days=20), eff_to=t_split))
    reg_hist.register(_cls("XYZ", "NEW_SEC", "New Sector", eff_from=t_split, eff_to=None))
    assert reg_hist.resolve_as_of(provider_instrument_key="XYZ", market="UNITED_STATES", as_of=CUTOFF - timedelta(days=10)).sector_id == "OLD_SEC"  # type: ignore[union-attr]
    assert reg_hist.resolve_as_of(provider_instrument_key="XYZ", market="UNITED_STATES", as_of=CUTOFF).sector_id == "NEW_SEC"  # type: ignore[union-attr]

    # 5. One extreme company cannot dominate due to configured caps
    weights, mode, cap_applied = compute_capped_weights(
        raw_values=[1000.0, 10.0, 10.0, 10.0],
        requested_mode=WeightingMode.MARKET_CAP_CAPPED,
        max_weight=0.35,
    )
    assert mode == WeightingMode.MARKET_CAP_CAPPED
    assert cap_applied is True
    assert max(weights) <= 0.350001

    # Missing market cap falls back to EQUAL_WEIGHT without fabricating values
    w_eq, mode_eq, _ = compute_capped_weights(
        raw_values=[1000.0, None, 10.0],
        requested_mode=WeightingMode.MARKET_CAP_CAPPED,
        max_weight=0.35,
    )
    assert mode_eq == WeightingMode.EQUAL_WEIGHT
    assert len(w_eq) == 3

    eng = SectorMarketAggregationEngine(classification_registry=reg)

    # 1 & 15. All positive companies in TECH + all negative in FIN
    mkt_res = eng.evaluate_market(
        provider_code="ALPACA",
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        company_inputs=[
            _inp("AAPL", buy=82.0, sell=12.0, mtf_conf=_conf("AAPL")),
            _inp("MSFT", buy=78.0, sell=15.0, mtf_conf=_conf("MSFT")),
            _inp("NVDA", buy=85.0, sell=10.0, mtf_conf=_conf("NVDA")),
            _inp("JPM", buy=15.0, sell=80.0),
            _inp("BAC", buy=12.0, sell=78.0),
            # 6. Unclassified instrument excluded from sectors
            _inp("UNKN", buy=90.0, sell=5.0),
        ],
        evaluation_cutoff=CUTOFF,
    )
    by_sec = {s.sector_id: s for s in mkt_res.sector_results}
    assert by_sec["TECH"].breadth.breadth_classification == BreadthClassification.BROAD_BUYING
    assert by_sec["TECH"].sector_buying_strength > 75.0
    assert by_sec["FIN"].breadth.breadth_classification == BreadthClassification.BROAD_SELLING
    assert by_sec["FIN"].sector_selling_strength > 75.0
    assert mkt_res.eligible_sector_count == 2
    assert any(e.reason == ExclusionReason.UNCLASSIFIED_SECTOR for e in mkt_res.excluded_observations)


# --- 3, 4, 10-23: Mixed/narrow/conflicted, quality exclusions, currency, look-ahead, MTF ---


def test_quality_exclusions_timeframes_currency_and_lookahead() -> None:
    reg = SectorClassificationRegistry()
    for sym, sid in [("A", "S1"), ("B", "S1"), ("C", "S1"), ("D", "S2"), ("E", "S2"), ("F", "S2")]:
        reg.register(_cls(sym, sid, sid))

    eng = SectorMarketAggregationEngine(classification_registry=reg)

    # 3, 17, 18, 19, 20, 21. Mixed + neutral vs conflicted + timeframe disagreement
    res_mix = eng.evaluate_market(
        provider_code="ALPACA",
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        company_inputs=[
            _inp("A", buy=80.0, sell=15.0, mtf_conf=_conf("A", st=TimeframeDirection.BUY, mt=TimeframeDirection.NEUTRAL, lt=TimeframeDirection.NEUTRAL)),
            _inp("B", buy=30.0, sell=28.0),  # NEUTRAL
            _inp("C", buy=65.0, sell=62.0),  # CONFLICTED
            # 10-13, 22, 23: Missing, Stale, Invalid, Currency mismatch, Future look-ahead
            _inp("D", with_score=False),
            _inp("E", status=ScoreStatus.STALE),
            _inp("F", status=ScoreStatus.INVALID),
        ],
        evaluation_cutoff=CUTOFF,
    )
    by_s = {s.sector_id: s for s in res_mix.sector_results}
    assert by_s["S1"].breadth.neutral_count == 1
    assert by_s["S1"].breadth.conflicted_count == 1
    assert "SHORT_TERM_WITHOUT_LONG_SUPPORT" in by_s["S1"].timeframe_summary.disagreements
    assert by_s["S2"].status in (AggregationStatus.INVALID, AggregationStatus.INSUFFICIENT_DATA)
    assert res_mix.missing_instrument_count == 1
    assert res_mix.stale_instrument_count == 1
    assert res_mix.invalid_instrument_count == 1

    # 22 & 23. Currency mismatch & future look-ahead blocked
    res_guard = eng.evaluate_market(
        provider_code="ALPACA",
        market="UNITED_STATES",
        currency="USD",
        timeframe="1h",
        company_inputs=[
            _inp("A", currency="INR"),
            _inp("B", end_dt=CUTOFF + timedelta(hours=1)),
        ],
        evaluation_cutoff=CUTOFF,
    )
    assert res_guard.status == AggregationStatus.INSUFFICIENT_DATA
    assert any(e.reason == ExclusionReason.CURRENCY_MISMATCH for e in res_guard.excluded_observations)
    assert any(e.reason == ExclusionReason.FUTURE_LOOKAHEAD for e in res_guard.excluded_observations)


# --- 24-30: Personal isolation, entitlement, DB persistence, idempotency, APIs ---


@pytest.mark.asyncio
async def test_aggregation_isolation_db_events_and_apis() -> None:
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")

    reg = SectorClassificationRegistry()
    reg.register(_cls("AAPL", "TECH", "Technology"))
    reg.register(_cls("MSFT", "TECH", "Technology"))
    reg.register(_cls("JPM", "FIN", "Financials"))
    reg.register(_cls("BAC", "FIN", "Financials"))
    reg.register(_cls("NSE_EQ|RELIANCE", "ENERGY", "Energy", market="INDIA"))

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        svc = SectorMarketAggregationService(
            policy_service=policy,
            engine=SectorMarketAggregationEngine(classification_registry=reg),
            session=session,
            redis_client=mock_redis,
        )

        # 25. Entitlement rejection
        with pytest.raises(DataAccessDeniedError):
            await svc.evaluate_market(
                provider_code="TWELVE_DATA",
                market="UNITED_STATES",
                currency="USD",
                timeframe="1h",
                company_inputs=[],
                evaluation_cutoff=CUTOFF,
                persist=False,
                publish_event=False,
            )

        # 24 & 26. Personal Upstox unsupported execution flow isolated to personal tables & streams
        up_res = await svc.evaluate_market(
            provider_code="UPSTOX",
            market="INDIA",
            currency="INR",
            timeframe="1h",
            company_inputs=[
                _inp(
                    "NSE_EQ|RELIANCE",
                    provider="UPSTOX",
                    market="INDIA",
                    currency="INR",
                    status=ScoreStatus.UNSUPPORTED_PROVIDER,
                    classification=DataClassification.PERSONAL_RESTRICTED,
                )
            ],
            evaluation_cutoff=CUTOFF,
            data_classification=DataClassification.PERSONAL_RESTRICTED,
            requested_scope=DataAccessScope.PERSONAL,
            persist=True,
            publish_event=True,
        )
        assert up_res.status == AggregationStatus.UNSUPPORTED_PROVIDER

        # Valid ALPACA market aggregation persisted & published
        alp_res = await svc.evaluate_market(
            provider_code="ALPACA",
            market="UNITED_STATES",
            currency="USD",
            timeframe="1h",
            company_inputs=[
                _inp("AAPL", buy=82.0, sell=12.0),
                _inp("MSFT", buy=78.0, sell=15.0),
                _inp("JPM", buy=75.0, sell=18.0),
                _inp("BAC", buy=72.0, sell=20.0),
            ],
            evaluation_cutoff=CUTOFF,
            persist=True,
            publish_event=True,
        )
        assert alp_res.status == AggregationStatus.READY
        assert alp_res.eligible_sector_count == 2

        # 9 & 28. Idempotency (duplicate evaluation doesn't duplicate Redis events)
        before = svc.published_events
        await svc.evaluate_market(
            provider_code="ALPACA",
            market="UNITED_STATES",
            currency="USD",
            timeframe="1h",
            company_inputs=[
                _inp("AAPL", buy=82.0, sell=12.0),
                _inp("MSFT", buy=78.0, sell=15.0),
                _inp("JPM", buy=75.0, sell=18.0),
                _inp("BAC", buy=72.0, sell=20.0),
            ],
            evaluation_cutoff=CUTOFF,
            persist=True,
            publish_event=True,
        )
        assert svc.published_events == before

        # 26. Personal stream isolation
        for call in mock_redis.xadd.call_args_list:
            stream_name, fields = call.args[0], call.args[1]
            if "INDIA" in str(fields):
                assert stream_name.startswith("ifi:personal:")

        # DB isolation check
        assert (await session.execute(select(func.count()).select_from(MarketMarketAggregation))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(PersonalMarketAggregation))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(MarketSectorAggregation))).scalar_one() >= 2
        assert (await session.execute(select(func.count()).select_from(PersonalSectorAggregation))).scalar_one() >= 1

        # Clean up test DB rows
        await session.execute(delete(MarketAggregationHistory))
        await session.execute(delete(MarketMarketAggregation))
        await session.execute(delete(PersonalMarketAggregation))
        await session.execute(delete(MarketSectorAggregation))
        await session.execute(delete(PersonalSectorAggregation))
        await session.commit()

    await engine.dispose()

    # 27. API endpoints & isolation
    settings = Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6380/0",
        ENABLE_LIVE_TRADING=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.data_access_policy_service = policy
        app.state.aggregation_service = svc

        r_h = client.get("/api/v1/market-flow/aggregation/health")
        assert r_h.status_code == 200 and r_h.json()["calculation_version"] == "2.3.6"

        r_mkts = client.get("/api/v1/market-flow/aggregation/markets")
        assert r_mkts.status_code == 200 and r_mkts.json()["total"] == 1
        assert r_mkts.json()["items"][0]["market"] == "UNITED_STATES"

        assert client.get("/api/v1/market-flow/aggregation/sectors").status_code == 200
        assert client.get("/api/v1/market-flow/aggregation/sectors/TECH").status_code == 200
        assert client.get("/api/v1/market-flow/aggregation/markets/UNITED_STATES").status_code == 200
        assert client.get("/api/v1/market-flow/aggregation/coverage").status_code == 200
        assert client.get("/api/v1/market-flow/aggregation/history").status_code == 200

        # Personal INDIA market hidden from shared TEAM scope
        assert client.get("/api/v1/market-flow/aggregation/markets/INDIA").status_code == 404
        assert client.get("/api/v1/market-flow/aggregation/markets/INDIA?scope=PERSONAL").status_code == 200

    assert settings.ENABLE_LIVE_TRADING is False
