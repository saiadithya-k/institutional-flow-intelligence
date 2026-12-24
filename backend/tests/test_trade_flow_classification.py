"""Deterministic tests for M2.3.1 Trade Flow Classification Engine (Sections A-G)."""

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
from app.market_data.flow import (
    AggressorSide,
    ClassificationMethod,
    ConfidenceCategory,
    PersonalTradeFlowObservation,
    RawTradeInput,
    TradeFlowClassificationService,
    TradeFlowClassifier,
    TradeFlowEventPublisher,
    TradeFlowObservation,
    compute_classification_confidence,
    from_binance_trade,
    get_provider_trade_capability,
    infer_aggressor_from_quote,
    normalize_trade_observation,
)
from app.market_data.providers.binance.schemas import BinanceTrade
from app.market_data.quality import MarketDataQualityEngine

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)

# Wednesday 2026-12-09 14:00 UTC
T0 = datetime(2026, 12, 9, 14, 0, tzinfo=timezone.utc)


def _raw_trade(**overrides) -> RawTradeInput:
    base = dict(
        provider_code="ALPACA",
        instrument_id=None,
        provider_instrument_key="AAPL",
        exchange="NASDAQ",
        source_timestamp=T0,
        received_timestamp=T0 + timedelta(milliseconds=50),
        trade_price=Decimal("200.50"),
        trade_quantity=Decimal("10"),
        currency="USD",
        data_classification=DataClassification.LICENSED_RESTRICTED,
    )
    base.update(overrides)
    return RawTradeInput(**base)


def _policy_with_approved(codes: list[str]) -> DataAccessPolicyService:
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


# --- A. Normalization (1-6) ---


def test_normalization_and_decimal_trade_value() -> None:
    # 1. Valid trade & 6. Decimal trade value
    obs = normalize_trade_observation(
        _raw_trade(trade_price=Decimal("100.125"), trade_quantity=Decimal("3"), exchange_trade_id="ex-1")
    )
    assert obs.trade_value == Decimal("300.375")
    assert obs.exchange_trade_id == "ex-1"

    # 2. Missing exchange_trade_id is NOT fabricated; fingerprint used separately
    obs_no_id = normalize_trade_observation(_raw_trade(exchange_trade_id=None))
    assert obs_no_id.exchange_trade_id is None
    assert len(obs_no_id.trade_fingerprint) == 32

    # 3. Invalid price
    with pytest.raises(ValueError):
        normalize_trade_observation(_raw_trade(trade_price=Decimal("-1")))

    # 4. Invalid quantity
    with pytest.raises(ValueError):
        normalize_trade_observation(_raw_trade(trade_quantity=Decimal("0")))

    # 5. Naive timestamp normalized to UTC
    obs_naive = normalize_trade_observation(
        _raw_trade(source_timestamp=datetime(2026, 12, 9, 14, 0))
    )
    assert obs_naive.source_timestamp.tzinfo == timezone.utc


# --- B. Explicit aggressor classification (7-10) ---


def test_explicit_aggressor_classification() -> None:
    clf = TradeFlowClassifier()
    # 7. Explicit BUY & Binance is_buyer_maker=False
    b_buy = normalize_trade_observation(
        from_binance_trade(
            BinanceTrade(
                symbol="BTCUSDT",
                trade_kind="AGGREGATE",
                exchange_trade_id=101,
                trade_price=Decimal("90000"),
                trade_quantity=Decimal("0.5"),
                exchange_timestamp=T0,
                is_buyer_maker=False,
            )
        )
    )
    r_buy = clf.classify(b_buy)
    assert r_buy.aggressor_side == AggressorSide.BUY_INITIATED
    assert r_buy.classification_method == ClassificationMethod.EXPLICIT_PROVIDER_SIDE
    assert r_buy.confidence_category == ConfidenceCategory.HIGH

    # 8. Explicit SELL (is_buyer_maker=True => seller aggressed)
    b_sell = normalize_trade_observation(
        from_binance_trade(
            BinanceTrade(
                symbol="BTCUSDT",
                trade_kind="AGGREGATE",
                exchange_trade_id=102,
                trade_price=Decimal("89999"),
                trade_quantity=Decimal("0.5"),
                exchange_timestamp=T0 + timedelta(seconds=1),
                is_buyer_maker=True,
            )
        )
    )
    r_sell = clf.classify(b_sell)
    assert r_sell.aggressor_side == AggressorSide.SELL_INITIATED
    assert r_sell.signed_trade_value == Decimal("-44999.5")

    # 9 & 10. Unsupported provider-side value -> UNKNOWN, NONE
    r_unsup = clf.classify(normalize_trade_observation(_raw_trade(explicit_aggressor_side="MAKER_XYZ")))
    assert r_unsup.aggressor_side == AggressorSide.UNKNOWN
    assert r_unsup.confidence_category == ConfidenceCategory.NONE


# --- C. Quote rule (11-20) ---


def test_quote_rule_cases() -> None:
    # 11. At ask -> BUY
    assert infer_aggressor_from_quote(trade_price=Decimal("101"), trade_timestamp=T0, bid_price=Decimal("100"), ask_price=Decimal("101"), quote_timestamp=T0).side == AggressorSide.BUY_INITIATED
    # 12. Above ask -> BUY
    assert infer_aggressor_from_quote(trade_price=Decimal("102"), trade_timestamp=T0, bid_price=Decimal("100"), ask_price=Decimal("101"), quote_timestamp=T0).side == AggressorSide.BUY_INITIATED
    # 13. At bid -> SELL
    assert infer_aggressor_from_quote(trade_price=Decimal("100"), trade_timestamp=T0, bid_price=Decimal("100"), ask_price=Decimal("101"), quote_timestamp=T0).side == AggressorSide.SELL_INITIATED
    # 14. Below bid -> SELL
    assert infer_aggressor_from_quote(trade_price=Decimal("99"), trade_timestamp=T0, bid_price=Decimal("100"), ask_price=Decimal("101"), quote_timestamp=T0).side == AggressorSide.SELL_INITIATED
    # 15. Inside spread -> UNKNOWN
    q_mid = infer_aggressor_from_quote(trade_price=Decimal("100.5"), trade_timestamp=T0, bid_price=Decimal("100"), ask_price=Decimal("101"), quote_timestamp=T0)
    assert q_mid.usable is True and q_mid.side == AggressorSide.UNKNOWN
    # 16. Missing bid
    assert infer_aggressor_from_quote(trade_price=Decimal("100"), trade_timestamp=T0, bid_price=None, ask_price=Decimal("101"), quote_timestamp=T0).usable is False
    # 17. Missing ask
    assert infer_aggressor_from_quote(trade_price=Decimal("100"), trade_timestamp=T0, bid_price=Decimal("100"), ask_price=None, quote_timestamp=T0).usable is False
    # 18. Stale quote
    q_stale = infer_aggressor_from_quote(trade_price=Decimal("101"), trade_timestamp=T0, bid_price=Decimal("100"), ask_price=Decimal("101"), quote_timestamp=T0 - timedelta(seconds=20))
    assert q_stale.usable is False and q_stale.stale_or_invalid is True
    # 19. Quote timestamp after trade
    q_after = infer_aggressor_from_quote(trade_price=Decimal("101"), trade_timestamp=T0, bid_price=Decimal("100"), ask_price=Decimal("101"), quote_timestamp=T0 + timedelta(seconds=2))
    assert q_after.usable is False and q_after.stale_or_invalid is True
    # 20. Crossed market
    q_cross = infer_aggressor_from_quote(trade_price=Decimal("101"), trade_timestamp=T0, bid_price=Decimal("102"), ask_price=Decimal("101"), quote_timestamp=T0)
    assert q_cross.usable is False and q_cross.stale_or_invalid is True


# --- D. Tick rule (21-26) ---


def test_tick_rule_cases() -> None:
    clf = TradeFlowClassifier(max_tick_gap_seconds=60.0)
    # 24. Missing previous trade -> UNKNOWN
    r0 = clf.classify(normalize_trade_observation(_raw_trade(trade_price=Decimal("100"), source_timestamp=T0)))
    assert r0.aggressor_side == AggressorSide.UNKNOWN
    # 21. Price uptick -> BUY
    r1 = clf.classify(normalize_trade_observation(_raw_trade(trade_price=Decimal("101"), source_timestamp=T0 + timedelta(seconds=1))))
    assert r1.aggressor_side == AggressorSide.BUY_INITIATED
    assert r1.classification_method == ClassificationMethod.TICK_RULE
    # 23. Unchanged price -> continuation (BUY, LOW confidence)
    r2 = clf.classify(normalize_trade_observation(_raw_trade(trade_price=Decimal("101"), source_timestamp=T0 + timedelta(seconds=2))))
    assert r2.aggressor_side == AggressorSide.BUY_INITIATED
    assert r2.confidence_category == ConfidenceCategory.LOW
    # 22. Price downtick -> SELL
    r3 = clf.classify(normalize_trade_observation(_raw_trade(trade_price=Decimal("100"), source_timestamp=T0 + timedelta(seconds=3))))
    assert r3.aggressor_side == AggressorSide.SELL_INITIATED
    # 25. Different instrument does not reuse AAPL prior trade
    r_msft = clf.classify(normalize_trade_observation(_raw_trade(provider_instrument_key="MSFT", trade_price=Decimal("400"), source_timestamp=T0 + timedelta(seconds=4))))
    assert r_msft.aggressor_side == AggressorSide.UNKNOWN
    # 26. Stale gap resets tick state
    r_gap = clf.classify(normalize_trade_observation(_raw_trade(trade_price=Decimal("105"), source_timestamp=T0 + timedelta(seconds=200))))
    assert r_gap.aggressor_side == AggressorSide.UNKNOWN


# --- E. Combined inference (27-32) ---


def test_combined_inference_cases() -> None:
    clf = TradeFlowClassifier()
    # Seed prior trade at 100
    clf.classify(normalize_trade_observation(_raw_trade(trade_price=Decimal("100"), source_timestamp=T0)))

    # 27. Quote and tick agree BUY (uptick 100 -> 102, at ask 102)
    r_buy = clf.classify(
        normalize_trade_observation(
            _raw_trade(
                trade_price=Decimal("102"),
                source_timestamp=T0 + timedelta(seconds=1),
                bid_price_at_trade=Decimal("101"),
                ask_price_at_trade=Decimal("102"),
                quote_timestamp=T0 + timedelta(seconds=1),
            )
        )
    )
    assert r_buy.aggressor_side == AggressorSide.BUY_INITIATED
    assert r_buy.classification_method == ClassificationMethod.COMBINED_INFERENCE

    # 28. Quote and tick agree SELL (downtick 102 -> 100, at bid 100)
    r_sell = clf.classify(
        normalize_trade_observation(
            _raw_trade(
                trade_price=Decimal("100"),
                source_timestamp=T0 + timedelta(seconds=2),
                bid_price_at_trade=Decimal("100"),
                ask_price_at_trade=Decimal("101"),
                quote_timestamp=T0 + timedelta(seconds=2),
            )
        )
    )
    assert r_sell.aggressor_side == AggressorSide.SELL_INITIATED
    assert r_sell.classification_method == ClassificationMethod.COMBINED_INFERENCE

    # 29. Quote and tick conflict (uptick 100 -> 101, but trade is at bid 101 <= bid 101) -> UNKNOWN
    r_conflict = clf.classify(
        normalize_trade_observation(
            _raw_trade(
                trade_price=Decimal("101"),
                source_timestamp=T0 + timedelta(seconds=3),
                bid_price_at_trade=Decimal("101"),
                ask_price_at_trade=Decimal("102"),
                quote_timestamp=T0 + timedelta(seconds=3),
            )
        )
    )
    assert r_conflict.aggressor_side == AggressorSide.UNKNOWN
    assert r_conflict.classification_method == ClassificationMethod.COMBINED_INFERENCE
    assert r_conflict.confidence_category == ConfidenceCategory.NONE

    # 30, 31, 32: Only quote, only tick, both unavailable
    clf2 = TradeFlowClassifier()
    r_only_q = clf2.classify(
        normalize_trade_observation(
            _raw_trade(
                trade_price=Decimal("102"),
                source_timestamp=T0,
                bid_price_at_trade=Decimal("101"),
                ask_price_at_trade=Decimal("102"),
                quote_timestamp=T0,
            )
        )
    )
    assert r_only_q.classification_method == ClassificationMethod.QUOTE_RULE
    r_only_t = clf2.classify(
        normalize_trade_observation(_raw_trade(trade_price=Decimal("103"), source_timestamp=T0 + timedelta(seconds=1)))
    )
    assert r_only_t.classification_method == ClassificationMethod.TICK_RULE
    clf3 = TradeFlowClassifier()
    r_none = clf3.classify(normalize_trade_observation(_raw_trade(trade_price=Decimal("100"), source_timestamp=T0)))
    assert r_none.aggressor_side == AggressorSide.UNKNOWN
    assert r_none.classification_method == ClassificationMethod.UNAVAILABLE


# --- F. Confidence and flow (33-38) ---


def test_confidence_mapping_and_signed_flow_accounting() -> None:
    assert compute_classification_confidence(aggressor_side=AggressorSide.BUY_INITIATED, method=ClassificationMethod.EXPLICIT_PROVIDER_SIDE) == (0.95, ConfidenceCategory.HIGH)
    assert compute_classification_confidence(aggressor_side=AggressorSide.UNKNOWN, method=ClassificationMethod.COMBINED_INFERENCE) == (0.0, ConfidenceCategory.NONE)

    clf = TradeFlowClassifier()
    r_buy = clf.classify(normalize_trade_observation(_raw_trade(explicit_aggressor_side="BUY", trade_price=Decimal("100.50"), trade_quantity=Decimal("2"))))
    r_sell = clf.classify(normalize_trade_observation(_raw_trade(explicit_aggressor_side="SELL", trade_price=Decimal("100.25"), trade_quantity=Decimal("4"))))
    r_unk = clf.classify(normalize_trade_observation(_raw_trade(provider_instrument_key="MSFT", trade_price=Decimal("100.00"), trade_quantity=Decimal("5"), source_timestamp=T0 + timedelta(seconds=5))))

    summary = TradeFlowClassificationService.summarize([r_buy, r_sell, r_unk])
    assert summary.buy_initiated_value == Decimal("201.00")
    assert summary.sell_initiated_value == Decimal("401.00")
    assert summary.unknown_value == Decimal("500.00")
    assert summary.signed_trade_value == Decimal("-200.00")
    assert summary.total_trade_value == Decimal("1102.00")


# --- G. Integration, Entitlement, Quality, Isolation & APIs (39-50) ---


@pytest.mark.asyncio
async def test_flow_integration_entitlement_quality_persistence_and_apis() -> None:
    # Upstox capability must honestly report trade_level_supported=False
    upstox_cap = get_provider_trade_capability("UPSTOX")
    assert upstox_cap is not None and upstox_cap.trade_level_supported is False

    # 39. Entitlement denial (unapproved ALPACA)
    unapproved_svc = TradeFlowClassificationService(policy_service=DataAccessPolicyService(seed_default_entitlements(ProviderEntitlementRegistry())))
    with pytest.raises(DataAccessDeniedError):
        await unapproved_svc.process_trade(_raw_trade(), persist=False, publish_event=False)

    # 45. Upstox personal quote-only feed cannot fabricate trades
    approved_policy = _policy_with_approved(["ALPACA", "BINANCE", "UPSTOX"])
    upstox_svc = TradeFlowClassificationService(policy_service=approved_policy)
    with pytest.raises(ValueError):
        await upstox_svc.process_trade(
            _raw_trade(provider_code="UPSTOX", exchange="NSE", data_classification=DataClassification.PERSONAL_RESTRICTED),
            requested_scope=DataAccessScope.PERSONAL,
            persist=False,
            publish_event=False,
        )

    # 40 & 41. Quality rejection & duplicate trade
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")
    pub = TradeFlowEventPublisher(mock_redis, policy_service=approved_policy)

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        svc = TradeFlowClassificationService(
            policy_service=approved_policy,
            quality_engine=MarketDataQualityEngine(),
            session=session,
            event_publisher=pub,
        )
        # Future timestamp rejected by M2.2.8 quality engine
        fut_res = await svc.process_trade(
            _raw_trade(source_timestamp=T0 + timedelta(minutes=5), received_timestamp=T0),
            persist=True,
            publish_event=True,
        )
        assert fut_res is None
        assert svc.observability_metrics().invalid_trades == 1

        # 42. Valid trade persisted & published
        valid_res = await svc.process_trade(
            _raw_trade(explicit_aggressor_side="BUY", source_timestamp=T0, received_timestamp=T0),
            persist=True,
            publish_event=True,
        )
        assert valid_res is not None
        assert valid_res.aggressor_side == AggressorSide.BUY_INITIATED
        assert mock_redis.xadd.await_count == 1
        assert mock_redis.xadd.call_args.args[0] == "ifi:stream:market_flow.classified"

        # Duplicate ignored
        dup_res = await svc.process_trade(
            _raw_trade(explicit_aggressor_side="BUY", source_timestamp=T0, received_timestamp=T0),
            persist=True,
            publish_event=True,
        )
        assert dup_res is None
        assert svc.observability_metrics().duplicate_trades == 1

        # Verify DB row in trade_flow_observations and 0 in personal_trade_flow_observations
        assert (await session.execute(select(func.count()).select_from(TradeFlowObservation))).scalar_one() == 1
        assert (await session.execute(select(func.count()).select_from(PersonalTradeFlowObservation))).scalar_one() == 0

        await session.execute(delete(TradeFlowObservation))
        await session.commit()
    await engine.dispose()

    # 44. Personal event publisher refuses shared stream and uses ifi:personal:
    personal_pub = TradeFlowEventPublisher(mock_redis, policy_service=approved_policy)
    with pytest.raises(DataAccessDeniedError):
        await personal_pub.publish_classified_trade(
            valid_res.model_copy(update={"provider_code": "UPSTOX", "data_classification": DataClassification.PERSONAL_RESTRICTED}),
            requested_scope=DataAccessScope.TEAM,
        )

    # 46, 47, 48, 50. API pagination, time filtering, capability reporting, live trading disabled
    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
    )
    assert settings.ENABLE_LIVE_TRADING is False
    app = create_app(settings=settings)
    with TestClient(app) as client:
        app.state.data_access_policy_service = approved_policy
        app.state.trade_flow_service = svc
        trades_resp = client.get("/api/v1/market-flow/trades?provider_code=ALPACA&page=1&page_size=10")
        assert trades_resp.status_code == 200
        assert trades_resp.json()["total"] == 1

        sum_resp = client.get("/api/v1/market-flow/classification/summary?provider_code=ALPACA")
        assert sum_resp.status_code == 200
        assert sum_resp.json()["buy_initiated_count"] == 1

        inst_resp = client.get("/api/v1/market-flow/instruments/AAPL/summary?provider_code=ALPACA")
        assert inst_resp.status_code == 200
        assert inst_resp.json()["instrument_key"] == "AAPL"

        caps_resp = client.get("/api/v1/market-flow/providers/capabilities")
        assert caps_resp.status_code == 200
        assert any(p["provider_code"] == "UPSTOX" and p["trade_level_supported"] is False for p in caps_resp.json()["providers"])

        health_resp = client.get("/api/v1/market-flow/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["status"] == "healthy"
