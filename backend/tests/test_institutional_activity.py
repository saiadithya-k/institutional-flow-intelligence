"""Deterministic tests for M2.3.3 Institutional Activity Detection Engine (Sections A-I)."""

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
    TradeFlowClassificationResult,
)
from app.market_data.institutional import (
    AccumulationPattern,
    CandidateLifecycleStatus,
    CandidateType,
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectionInputContract,
    DetectorStatus,
    DivergenceCategory,
    InstitutionalActivityCandidate,
    InstitutionalActivityEngine,
    InstitutionalActivityEvidence,
    InstitutionalActivityHistory,
    InstitutionalActivityService,
    PersonalInstitutionalActivityCandidate,
    compute_detection_confidence,
    detect_accumulation_distribution,
    detect_large_trades,
    detect_price_flow_divergence,
    detect_repeated_activity,
    detect_sustained_flow,
    detect_value_anomaly,
    detect_volume_anomaly,
)

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)

T0 = datetime(2026, 12, 9, 14, 0, tzinfo=timezone.utc)


def _win(
    offset_min: int = 0,
    *,
    buy_qty: Decimal = Decimal("10"),
    sell_qty: Decimal = Decimal("10"),
    unk_qty: Decimal = Decimal("0"),
    price: Decimal = Decimal("100"),
    open_p: Decimal | None = Decimal("100"),
    close_p: Decimal | None = Decimal("100"),
    provider: str = "ALPACA",
    currency: str = "USD",
    status: AggregateStatus = AggregateStatus.FINAL,
    coverage: float = 1.0,
    elapsed: float = 1.0,
    classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
) -> DetectionInputContract:
    ws = T0 + timedelta(minutes=offset_min)
    we = ws + timedelta(minutes=1)
    b_val = buy_qty * price
    s_val = sell_qty * price
    u_val = unk_qty * price
    tot_dir = buy_qty + sell_qty
    imb = ((buy_qty - sell_qty) / tot_dir) if tot_dir > Decimal("0") else None
    tot_all = tot_dir + unk_qty
    unk_r = (unk_qty / tot_all) if tot_all > Decimal("0") else None
    return DetectionInputContract(
        provider_code=provider,
        provider_instrument_key="AAPL",
        market="UNITED_STATES",
        currency=currency,
        timeframe="1m",
        window_start=ws,
        window_end=we,
        buy_quantity=buy_qty,
        sell_quantity=sell_qty,
        unknown_quantity=unk_qty,
        buy_trade_value=b_val,
        sell_trade_value=s_val,
        unknown_trade_value=u_val,
        buy_trade_count=1 if buy_qty > 0 else 0,
        sell_trade_count=1 if sell_qty > 0 else 0,
        unknown_trade_count=1 if unk_qty > 0 else 0,
        volume_delta=buy_qty - sell_qty,
        trade_value_delta=b_val - s_val,
        volume_imbalance=imb,
        unknown_ratio=unk_r,
        aggregate_status=status,
        classification_coverage=coverage,
        elapsed_fraction=elapsed,
        open_price=open_p,
        close_price=close_p,
        source_watermark=we,
        data_classification=classification,
    )


def _trade(
    offset_sec: int,
    *,
    side: AggressorSide = AggressorSide.BUY_INITIATED,
    qty: Decimal = Decimal("10"),
    fp: str | None = None,
) -> TradeFlowClassificationResult:
    ts = T0 + timedelta(seconds=offset_sec)
    price = Decimal("100")
    val = price * qty
    return TradeFlowClassificationResult(
        observation_id=uuid4(),
        trade_fingerprint=fp or uuid4().hex,
        provider_instrument_key="AAPL",
        provider_code="ALPACA",
        exchange="NASDAQ",
        source_timestamp=ts,
        received_timestamp=ts,
        trade_price=price,
        trade_quantity=qty,
        trade_value=val,
        signed_trade_value=val if side == AggressorSide.BUY_INITIATED else (-val if side == AggressorSide.SELL_INITIATED else Decimal("0")),
        aggressor_side=side,
        classification_method=ClassificationMethod.QUOTE_RULE,
        confidence_score=0.85,
        confidence_category=ConfidenceCategory.HIGH,
        data_classification=DataClassification.LICENSED_RESTRICTED,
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


# --- A & B: Volume & Trade-Value anomalies (1-10) ---


def test_volume_and_value_anomalies() -> None:
    hist = [_win(i, buy_qty=Decimal("10"), sell_qty=Decimal("10")) for i in range(4)]
    cur_norm = _win(4, buy_qty=Decimal("10"), sell_qty=Decimal("10"))
    assert detect_volume_anomaly(cur_norm, hist).status == DetectorStatus.NOT_TRIGGERED

    # Partial window (elapsed=0.5, qty=25 -> normalized 50 vs baseline 20 -> 2.5x)
    cur_surge = _win(4, buy_qty=Decimal("20"), sell_qty=Decimal("5"), elapsed=0.5)
    ev_vol = detect_volume_anomaly(cur_surge, hist + [cur_surge])  # includes cur_surge to test no look-ahead
    assert ev_vol.status == DetectorStatus.TRIGGERED
    assert ev_vol.direction == DetectionDirection.BUY_SIDE
    assert ev_vol.measured_deviation == 2.5

    # Insufficient baseline
    assert detect_volume_anomaly(cur_surge, hist[:1]).status == DetectorStatus.INSUFFICIENT_DATA

    # Value anomaly respects currency isolation
    ev_val = detect_value_anomaly(cur_surge, hist)
    assert ev_val.status == DetectorStatus.TRIGGERED
    ev_inr = detect_value_anomaly(_win(4, buy_qty=Decimal("50"), currency="INR"), hist)
    assert ev_inr.status == DetectorStatus.INSUFFICIENT_DATA


# --- C: Sustained directional flow (11-17) ---


def test_sustained_directional_flow() -> None:
    buy_wins = [_win(i, buy_qty=Decimal("20"), sell_qty=Decimal("5")) for i in range(3)]
    r_buy = detect_sustained_flow(buy_wins)
    assert r_buy.status == DetectorStatus.TRIGGERED
    assert r_buy.direction == DetectionDirection.BUY_SIDE

    sell_wins = [_win(i, buy_qty=Decimal("5"), sell_qty=Decimal("20")) for i in range(3)]
    r_sell = detect_sustained_flow(sell_wins)
    assert r_sell.status == DetectorStatus.TRIGGERED
    assert r_sell.direction == DetectionDirection.SELL_SIDE

    mixed = [buy_wins[0], sell_wins[1], buy_wins[2]]
    assert detect_sustained_flow(mixed).status == DetectorStatus.NOT_TRIGGERED

    low_cov = [_win(i, buy_qty=Decimal("20"), sell_qty=Decimal("5"), coverage=0.30) for i in range(3)]
    assert detect_sustained_flow(low_cov).status == DetectorStatus.INSUFFICIENT_DATA
    assert detect_sustained_flow(buy_wins[:2]).status == DetectorStatus.INSUFFICIENT_DATA


# --- D & E: Large trades & repeated directional bursts (18-27) ---


def test_large_trades_and_repeated_bursts() -> None:
    baseline = [_trade(i, qty=Decimal("10") if i % 2 == 0 else Decimal("12")) for i in range(12)]
    normal_t = [_trade(20, qty=Decimal("11"))]
    assert detect_large_trades(normal_t, baseline).status == DetectorStatus.NOT_TRIGGERED
    assert detect_large_trades(normal_t, baseline[:3]).status == DetectorStatus.INSUFFICIENT_DATA

    large_buy = [_trade(21, side=AggressorSide.BUY_INITIATED, qty=Decimal("500"))]
    ev_lt = detect_large_trades(large_buy, baseline)
    assert ev_lt.status == DetectorStatus.TRIGGERED
    assert ev_lt.direction == DetectionDirection.BUY_SIDE

    large_unk = [_trade(22, side=AggressorSide.UNKNOWN, qty=Decimal("500"))]
    ev_unk = detect_large_trades(large_unk, baseline)
    assert ev_unk.status == DetectorStatus.TRIGGERED
    assert ev_unk.direction == DetectionDirection.UNKNOWN

    # Repeated buying bursts (2 bursts of 3 trades each, separated by a SELL trade)
    burst_trades = [
        _trade(1, side=AggressorSide.BUY_INITIATED, fp="b1"),
        _trade(1, side=AggressorSide.BUY_INITIATED, fp="b1"),  # duplicate ignored
        _trade(2, side=AggressorSide.BUY_INITIATED, fp="b2"),
        _trade(3, side=AggressorSide.BUY_INITIATED, fp="b3"),
        _trade(5, side=AggressorSide.SELL_INITIATED, fp="s1"),
        _trade(7, side=AggressorSide.BUY_INITIATED, fp="b4"),
        _trade(8, side=AggressorSide.BUY_INITIATED, fp="b5"),
        _trade(9, side=AggressorSide.BUY_INITIATED, fp="b6"),
    ]
    ev_rep = detect_repeated_activity(burst_trades)
    assert ev_rep.status == DetectorStatus.TRIGGERED
    assert ev_rep.direction == DetectionDirection.BUY_SIDE
    assert ev_rep.metadata["buy_bursts"] == 2


# --- F & G: Divergence & Accumulation/Distribution patterns (28-37) ---


def test_price_flow_divergence_and_accumulation_patterns() -> None:
    # Falling price + positive flow -> BUY_SIDE divergence
    w_div = _win(0, buy_qty=Decimal("30"), sell_qty=Decimal("5"), open_p=Decimal("100"), close_p=Decimal("98"))
    ev_div = detect_price_flow_divergence(w_div)
    assert ev_div.status == DetectorStatus.TRIGGERED
    assert ev_div.metadata["divergence_category"] == DivergenceCategory.FALLING_PRICE_POSITIVE_FLOW.value

    # Single correlated indicator (Volume + Value only = 1 independent category) -> NO_CLEAR_PATTERN
    hist = [_win(i, buy_qty=Decimal("10"), sell_qty=Decimal("10")) for i in range(4)]
    cur_single = _win(4, buy_qty=Decimal("50"), sell_qty=Decimal("5"))
    ev_vol = detect_volume_anomaly(cur_single, hist)
    ev_val = detect_value_anomaly(cur_single, hist)
    pat_single, _ = detect_accumulation_distribution(cur_single, [ev_vol, ev_val])
    assert pat_single == AccumulationPattern.NO_CLEAR_PATTERN

    # Multiple independent categories (Volume/Value + Divergence) -> POSSIBLE_ACCUMULATION
    ev_div2 = detect_price_flow_divergence(
        _win(4, buy_qty=Decimal("50"), sell_qty=Decimal("5"), open_p=Decimal("100"), close_p=Decimal("98"))
    )
    pat_multi, _ = detect_accumulation_distribution(cur_single, [ev_vol, ev_val, ev_div2])
    assert pat_multi == AccumulationPattern.POSSIBLE_ACCUMULATION


# --- H: Confidence & Candidate Lifecycle (38-47) ---


def test_confidence_and_candidate_lifecycle() -> None:
    engine = InstitutionalActivityEngine()
    hist = [_win(i, buy_qty=Decimal("10"), sell_qty=Decimal("10")) for i in range(4)]

    # 1st window -> DETECTED
    c1, _ = engine.evaluate(
        current=_win(4, buy_qty=Decimal("50"), sell_qty=Decimal("5"), open_p=Decimal("100"), close_p=Decimal("98")),
        historical_windows=hist,
    )
    assert c1 is not None
    assert c1.lifecycle_status == CandidateLifecycleStatus.DETECTED
    assert c1.confidence_category in (DetectionConfidenceCategory.MEDIUM, DetectionConfidenceCategory.HIGH)

    # 2nd window -> updates existing candidate (no duplicate), transitions to ACTIVE/STRENGTHENING/WEAKENING
    hist2 = hist + [_win(4, buy_qty=Decimal("10"), sell_qty=Decimal("10"))]
    c2, _ = engine.evaluate(
        current=_win(5, buy_qty=Decimal("55"), sell_qty=Decimal("5"), open_p=Decimal("100"), close_p=Decimal("98")),
        historical_windows=hist2,
    )
    assert c2 is not None
    assert c2.candidate_id == c1.candidate_id
    assert c2.lifecycle_status in (
        CandidateLifecycleStatus.ACTIVE,
        CandidateLifecycleStatus.STRENGTHENING,
        CandidateLifecycleStatus.WEAKENING,
    )
    assert len(c2.history) == 2
    assert len(engine.list_candidates()) == 1

    # Resolve & Invalidate
    resolved = engine.resolve_candidate(c1.candidate_key, reason="Test resolved")
    assert resolved is not None and resolved.lifecycle_status == CandidateLifecycleStatus.RESOLVED
    inv = engine.invalidate_candidate(c1.candidate_key, reason="Test invalidated")
    assert inv is not None and inv.lifecycle_status == CandidateLifecycleStatus.INVALIDATED
    assert compute_detection_confidence([], has_quality_failure=True)[1] == DetectionConfidenceCategory.INSUFFICIENT


# --- I: Integration, Isolation, Persistence, Events & APIs (48-56) ---


@pytest.mark.asyncio
async def test_institutional_service_isolation_db_events_and_apis() -> None:
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        svc = InstitutionalActivityService(
            policy_service=policy,
            session=session,
            redis_client=mock_redis,
        )

        # 48. Unapproved provider denied
        with pytest.raises(DataAccessDeniedError):
            await svc.process_window(
                current=_win(4, provider="TWELVE_DATA"),
                historical_windows=[],
                persist=False,
                publish_event=False,
            )

        # 52. Upstox quote-only feed excluded cleanly
        up_cand, _ = await svc.process_window(
            current=_win(4, provider="UPSTOX", classification=DataClassification.PERSONAL_RESTRICTED),
            historical_windows=[],
            requested_scope=DataAccessScope.PERSONAL,
            persist=False,
            publish_event=False,
        )
        assert up_cand is None
        assert svc.metrics().provider_exclusions == 1

        # Valid ALPACA detection persisted & published
        hist = [_win(i, buy_qty=Decimal("10"), sell_qty=Decimal("10")) for i in range(4)]
        cand, _ = await svc.process_window(
            current=_win(4, buy_qty=Decimal("50"), sell_qty=Decimal("5"), open_p=Decimal("100"), close_p=Decimal("98")),
            historical_windows=hist,
            persist=True,
            publish_event=True,
        )
        assert cand is not None
        assert mock_redis.xadd.await_count == 1
        assert mock_redis.xadd.call_args.args[0] == "ifi:stream:institutional.candidates"

        assert (await session.execute(select(func.count()).select_from(InstitutionalActivityCandidate))).scalar_one() == 1
        assert (await session.execute(select(func.count()).select_from(PersonalInstitutionalActivityCandidate))).scalar_one() == 0
        assert (await session.execute(select(func.count()).select_from(InstitutionalActivityEvidence))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(InstitutionalActivityHistory))).scalar_one() == 1

        await session.execute(delete(InstitutionalActivityHistory))
        await session.execute(delete(InstitutionalActivityEvidence))
        await session.execute(delete(InstitutionalActivityCandidate))
        await session.commit()
    await engine.dispose()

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
        app.state.institutional_activity_service = svc

        r_list = client.get("/api/v1/institutional-activity/candidates?market=UNITED_STATES&page=1&page_size=10")
        assert r_list.status_code == 200 and r_list.json()["total"] == 1
        cid = r_list.json()["items"][0]["candidate_id"]
        assert client.get(f"/api/v1/institutional-activity/candidates/{cid}").status_code == 200
        assert client.get("/api/v1/institutional-activity/instruments/AAPL/summary").status_code == 200
        assert len(client.get("/api/v1/institutional-activity/detectors").json()["detectors"]) == 7
        assert client.get("/api/v1/institutional-activity/evidence").status_code == 200
        assert client.get("/api/v1/institutional-activity/health").status_code == 200
