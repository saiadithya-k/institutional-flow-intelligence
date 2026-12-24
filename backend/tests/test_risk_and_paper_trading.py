"""Comprehensive tests for M3.6 Risk Management & Paper Execution Engine."""

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.database.base import Base
from app.entitlements.enums import AuthorizationStatus, DataAccessScope, DataClassification
from app.entitlements.policy import DataAccessPolicyService
from app.entitlements.registry import ProviderEntitlementRegistry, seed_default_entitlements
from app.main import create_app
from app.monitoring.service import PipelineMonitoringService
from app.paper_trading.enums import PaperOrderStatus, PaperOrderType
from app.paper_trading.models import (
    PaperAccountModel,
    PaperLedgerEntryModel,
    PaperOrderModel,
    PaperPositionModel,
    PaperTradeModel,
)
from app.paper_trading.schemas import CreatePaperAccountRequest, PlacePaperOrderRequest, TransactionCostConfig
from app.paper_trading.service import PaperTradingService
from app.risk.engine import compute_portfolio_risk, evaluate_order_risk
from app.risk.enums import OrderSide, RiskDecisionStatus
from app.risk.models import RiskEvaluationRecordModel, RiskLimitConfigModel
from app.risk.schemas import (
    RiskLimitsConfig,
    RiskOrderInput,
    RiskPortfolioContext,
    RiskPositionSnapshot,
)
from app.risk.service import RiskManagementService

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")


def _settings() -> Settings:
    return Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL=TEST_REDIS_URL,
        ENABLE_BACKGROUND_WORKERS=False,
        ENABLE_SCHEDULER_JOBS=False,
        ENABLE_LIVE_TRADING=False,
        ENABLE_PAPER_TRADING=True,
    )


def _approved_policy() -> DataAccessPolicyService:
    reg = ProviderEntitlementRegistry()
    seed_default_entitlements(reg)
    upstox = reg.get("UPSTOX")
    assert upstox is not None
    upstox.authorization_status = AuthorizationStatus.APPROVED
    upstox.access_scope = DataAccessScope.PERSONAL
    upstox.allowed_paper_trading = True
    return DataAccessPolicyService(reg)


def _make_order(account_id, **overrides) -> RiskOrderInput:
    now = datetime.now(timezone.utc)
    defaults = dict(
        account_id=account_id,
        symbol="RELIANCE",
        instrument_id=101,
        exchange="NSE",
        sector="ENERGY",
        provider_code="UPSTOX",
        access_scope=DataAccessScope.PERSONAL,
        side=OrderSide.BUY,
        quantity=Decimal("10"),
        reference_price=Decimal("2500"),
        price_timestamp=now,
        is_trading_session_open=True,
        is_instrument_eligible=True,
        estimated_fees=Decimal("10"),
    )
    defaults.update(overrides)
    return RiskOrderInput(**defaults)


def test_risk_engine_limits_freshness_entitlement_and_auditability() -> None:
    acct_id = uuid4()
    now = datetime.now(timezone.utc)
    policy = _approved_policy()
    limits = RiskLimitsConfig()
    ctx = RiskPortfolioContext(
        account_id=acct_id,
        initial_capital=Decimal("1000000"),
        cash_balance=Decimal("1000000"),
        peak_equity=Decimal("1000000"),
    )

    # 1. Valid order -> APPROVED with full audit fields
    ok = evaluate_order_risk(
        order=_make_order(acct_id, price_timestamp=now),
        portfolio=ctx,
        limits=limits,
        policy_service=policy,
        evaluation_time=now,
    )
    assert ok.decision == RiskDecisionStatus.APPROVED
    assert ok.rule_id == "RISK_APPROVED_ALL_GATES"
    assert ok.config_version == "3.6.0"
    assert "notional" in ok.inputs_evaluated

    # 2. Invalid quantity & invalid price
    bad_qty = evaluate_order_risk(
        order=_make_order(acct_id, quantity=Decimal("0"), reference_price=Decimal("-5"), price_timestamp=now),
        portfolio=ctx,
        limits=limits,
        policy_service=policy,
        evaluation_time=now,
    )
    assert bad_qty.decision == RiskDecisionStatus.REJECTED
    assert "INVALID_QUANTITY" in bad_qty.triggered_constraints
    assert "INVALID_REFERENCE_PRICE" in bad_qty.triggered_constraints

    # 3. Position size & concentration limit exceeded (notional 300k > 20% of 1M)
    big = evaluate_order_risk(
        order=_make_order(acct_id, quantity=Decimal("120"), reference_price=Decimal("2500"), price_timestamp=now),
        portfolio=ctx,
        limits=limits,
        policy_service=policy,
        evaluation_time=now,
    )
    assert big.decision == RiskDecisionStatus.REJECTED
    assert "MAX_POSITION_SIZE_EXCEEDED" in big.triggered_constraints
    assert "MAX_INSTRUMENT_CONCENTRATION_EXCEEDED" in big.triggered_constraints

    # 4. Exposure & sector concentration limits
    ctx_exposed = RiskPortfolioContext(
        account_id=acct_id,
        initial_capital=Decimal("1000000"),
        cash_balance=Decimal("150000"),
        peak_equity=Decimal("1000000"),
        positions=[
            RiskPositionSnapshot(
                symbol="ONGC",
                exchange="NSE",
                sector="ENERGY",
                quantity=Decimal("1000"),
                avg_entry_price=Decimal("850"),
                current_reference_price=Decimal("850"),
            )
        ],
    )
    exp_rej = evaluate_order_risk(
        order=_make_order(acct_id, quantity=Decimal("80"), reference_price=Decimal("2500"), price_timestamp=now),
        portfolio=ctx_exposed,
        limits=limits,
        policy_service=policy,
        evaluation_time=now,
    )
    assert exp_rej.decision == RiskDecisionStatus.REJECTED
    assert "MAX_PORTFOLIO_EXPOSURE_EXCEEDED" in exp_rej.triggered_constraints
    assert "MAX_SECTOR_CONCENTRATION_EXCEEDED" in exp_rej.triggered_constraints

    # 5. Daily loss & drawdown limits
    ctx_dd = RiskPortfolioContext(
        account_id=acct_id,
        initial_capital=Decimal("1000000"),
        cash_balance=Decimal("800000"),
        peak_equity=Decimal("1000000"),
        daily_realized_pnl=Decimal("-60000"),
    )
    dd_rej = evaluate_order_risk(
        order=_make_order(acct_id, quantity=Decimal("10"), reference_price=Decimal("2500"), price_timestamp=now),
        portfolio=ctx_dd,
        limits=limits,
        policy_service=policy,
        evaluation_time=now,
    )
    assert dd_rej.decision == RiskDecisionStatus.REJECTED
    assert "MAX_DAILY_LOSS_EXCEEDED" in dd_rej.triggered_constraints
    assert "MAX_PORTFOLIO_DRAWDOWN_EXCEEDED" in dd_rej.triggered_constraints

    # 6. Stale market data
    stale = evaluate_order_risk(
        order=_make_order(acct_id, price_timestamp=now - timedelta(seconds=600)),
        portfolio=ctx,
        limits=limits,
        policy_service=policy,
        evaluation_time=now,
    )
    assert stale.decision == RiskDecisionStatus.REJECTED
    assert "STALE_MARKET_DATA" in stale.triggered_constraints

    # 7. Unverified provider entitlement (BINANCE is UNVERIFIED)
    unverified = evaluate_order_risk(
        order=_make_order(
            acct_id,
            provider_code="BINANCE",
            access_scope=DataAccessScope.TEAM,
            price_timestamp=now,
        ),
        portfolio=ctx,
        limits=limits,
        policy_service=policy,
        evaluation_time=now,
    )
    assert unverified.decision == RiskDecisionStatus.REJECTED
    assert any(c.startswith("PROVIDER_ENTITLEMENT_DENIED") for c in unverified.triggered_constraints)


@pytest.mark.asyncio
async def test_paper_execution_accounting_reconstruction_and_rollback() -> None:
    engine = create_async_engine(TEST_PG_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[
                    RiskLimitConfigModel.__table__,
                    RiskEvaluationRecordModel.__table__,
                    PaperAccountModel.__table__,
                    PaperOrderModel.__table__,
                    PaperPositionModel.__table__,
                    PaperTradeModel.__table__,
                    PaperLedgerEntryModel.__table__,
                ],
            )
        )
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    policy = _approved_policy()
    mon = PipelineMonitoringService()
    risk_svc = RiskManagementService(policy_service=policy, monitoring_service=mon)
    paper_svc = PaperTradingService(
        settings=_settings(),
        risk_service=risk_svc,
        monitoring_service=mon,
    )
    now = datetime.now(timezone.utc)
    owner = f"owner-{uuid4().hex[:8]}"

    async with factory() as session:
        acct = await paper_svc.create_account(
            owner_id=owner,
            req=CreatePaperAccountRequest(name="M3.6 Test Account", base_currency="INR", initial_capital=Decimal("500000")),
            session=session,
        )
        await session.commit()

        # Market BUY order with slippage & fees
        buy_req = PlacePaperOrderRequest(
            account_id=acct.account_id,
            idempotency_key=f"buy-1-{uuid4().hex[:8]}",
            symbol="RELIANCE",
            instrument_id=101,
            exchange="NSE",
            sector="ENERGY",
            provider_code="UPSTOX",
            access_scope=DataAccessScope.PERSONAL,
            side=OrderSide.BUY,
            order_type=PaperOrderType.MARKET,
            quantity=Decimal("20"),
            reference_price=Decimal("2500"),
            price_timestamp=now,
            cost_config=TransactionCostConfig(slippage_bps=Decimal("10"), fee_bps=Decimal("5")),
        )
        buy_order = await paper_svc.place_order(owner_id=owner, req=buy_req, session=session)
        await session.commit()
        assert buy_order.status == PaperOrderStatus.FILLED
        assert buy_order.filled_quantity == Decimal("20")
        assert buy_order.avg_fill_price == Decimal("2502.500000")

        # Duplicate idempotency_key returns existing order without double-fill
        dup_order = await paper_svc.place_order(owner_id=owner, req=buy_req, session=session)
        assert dup_order.order_id == buy_order.order_id
        assert mon.get_risk_paper_snapshot().duplicate_order_preventions == 1

        # Partial fill on LIMIT BUY
        partial_order = await paper_svc.place_order(
            owner_id=owner,
            req=PlacePaperOrderRequest(
                account_id=acct.account_id,
                idempotency_key=f"buy-part-{uuid4().hex[:8]}",
                symbol="RELIANCE",
                instrument_id=101,
                exchange="NSE",
                sector="ENERGY",
                provider_code="UPSTOX",
                access_scope=DataAccessScope.PERSONAL,
                side=OrderSide.BUY,
                order_type=PaperOrderType.LIMIT,
                quantity=Decimal("10"),
                limit_price=Decimal("2510"),
                reference_price=Decimal("2500"),
                price_timestamp=now,
                available_fill_quantity=Decimal("4"),
            ),
            session=session,
        )
        await session.commit()
        assert partial_order.status == PaperOrderStatus.PARTIALLY_FILLED
        assert partial_order.filled_quantity == Decimal("4")

        # Pending STOP_LOSS + Cancel
        stop_order = await paper_svc.place_order(
            owner_id=owner,
            req=PlacePaperOrderRequest(
                account_id=acct.account_id,
                idempotency_key=f"sl-{uuid4().hex[:8]}",
                symbol="RELIANCE",
                instrument_id=101,
                exchange="NSE",
                sector="ENERGY",
                provider_code="UPSTOX",
                access_scope=DataAccessScope.PERSONAL,
                side=OrderSide.SELL,
                order_type=PaperOrderType.STOP_LOSS,
                quantity=Decimal("5"),
                stop_price=Decimal("2400"),
                reference_price=Decimal("2500"),
                price_timestamp=now,
            ),
            session=session,
        )
        assert stop_order.status == PaperOrderStatus.PENDING_TRIGGER
        cancelled = await paper_svc.cancel_order(order_id=stop_order.order_id, owner_id=owner, session=session)
        assert cancelled.status == PaperOrderStatus.CANCELLED
        await session.commit()

        # Sell 10 shares to realize P&L
        sell_order = await paper_svc.place_order(
            owner_id=owner,
            req=PlacePaperOrderRequest(
                account_id=acct.account_id,
                idempotency_key=f"sell-1-{uuid4().hex[:8]}",
                symbol="RELIANCE",
                instrument_id=101,
                exchange="NSE",
                sector="ENERGY",
                provider_code="UPSTOX",
                access_scope=DataAccessScope.PERSONAL,
                side=OrderSide.SELL,
                order_type=PaperOrderType.MARKET,
                quantity=Decimal("10"),
                reference_price=Decimal("2600"),
                price_timestamp=now,
            ),
            session=session,
        )
        await session.commit()
        assert sell_order.status == PaperOrderStatus.FILLED

        # Portfolio reconstruction from ledger must match stored cash & positions
        recon = await paper_svc.reconstruct_portfolio_from_ledger(
            account_id=acct.account_id, owner_id=owner, session=session
        )
        assert recon.integrity_ok is True
        assert recon.reconstructed_positions["RELIANCE"] == Decimal("14.000000")

        perf = await paper_svc.get_performance(account_id=acct.account_id, owner_id=owner, session=session)
        assert perf.ledger_integrity_ok is True
        assert perf.realized_pnl > Decimal("0")

        # Transaction rollback verification
        pre_cash = (await paper_svc.get_account(account_id=acct.account_id, owner_id=owner, session=session)).cash_balance
        try:
            await paper_svc.place_order(
                owner_id=owner,
                req=PlacePaperOrderRequest(
                    account_id=acct.account_id,
                    idempotency_key=f"rb-{uuid4().hex[:8]}",
                    symbol="TCS",
                    exchange="NSE",
                    provider_code="UPSTOX",
                    side=OrderSide.BUY,
                    order_type=PaperOrderType.MARKET,
                    quantity=Decimal("5"),
                    reference_price=Decimal("3000"),
                    price_timestamp=now,
                ),
                session=session,
            )
            raise RuntimeError("Simulated DB failure before commit")
        except RuntimeError:
            await session.rollback()

        post_cash = (await paper_svc.get_account(account_id=acct.account_id, owner_id=owner, session=session)).cash_balance
        assert post_cash == pre_cash

    await engine.dispose()


@pytest.mark.real_auth
def test_api_safety_guards_ownership_and_live_trading_blocked() -> None:
    app = create_app(_settings())
    from app.security.enums import PermissionCode, UserStatus
    from app.security.schemas import AuthenticatedPrincipal

    uid_a = uuid4()
    uid_b = uuid4()
    active_user = {"uid": uid_a, "name": "owner-a"}

    async def _principal_override() -> AuthenticatedPrincipal:
        return AuthenticatedPrincipal(
            user_id=active_user["uid"],
            email=f"{active_user['name']}@ifi.local",
            username=active_user["name"],
            status=UserStatus.ACTIVE,
            is_super_admin=False,
            roles=["TRADER"],
            permissions={
                PermissionCode.PAPER_READ.value,
                PermissionCode.PAPER_CREATE.value,
                PermissionCode.RISK_READ.value,
            },
        )

    from app.security.dependencies import get_current_user

    with TestClient(app) as client:
        # 1. Real trading endpoints fail closed with 403
        r_live1 = client.post("/api/v1/trading/orders", json={})
        assert r_live1.status_code == 403
        assert r_live1.json()["error"]["code"] == "LIVE_TRADING_DISABLED"

        r_live2 = client.post("/api/v1/paper/live-orders", json={})
        assert r_live2.status_code == 403

        # 2. Unauthenticated account creation rejected (401)
        r_unauth = client.post(
            "/api/v1/paper/accounts",
            json={"name": "NoAuth", "base_currency": "INR", "initial_capital": 100000},
        )
        assert r_unauth.status_code == 401

        # 3. Authenticated Risk health reports paper-only
        app.dependency_overrides[get_current_user] = _principal_override
        r_health = client.get("/api/v1/risk/health")
        assert r_health.status_code == 200
        assert r_health.json()["paper_trading_only"] is True
        assert r_health.json()["live_trading_enabled"] is False

        # 4. Owner A creates account; Owner B is rejected (403)
        r_create = client.post(
            "/api/v1/paper/accounts",
            json={"name": "OwnerA-Acct", "base_currency": "INR", "initial_capital": 100000},
        )
        assert r_create.status_code == 200
        acct_id = r_create.json()["account_id"]

        active_user["uid"] = uid_b
        active_user["name"] = "owner-b"
        r_forbidden = client.get(f"/api/v1/paper/accounts/{acct_id}")
        assert r_forbidden.status_code == 403
        assert r_forbidden.json()["error"]["code"] == "ACCOUNT_ACCESS_DENIED"
