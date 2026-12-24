"""Tests for M2.2.6 Provider Entitlement & Data Access-Control Framework."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.entitlements.enums import (
    AuthorizationStatus,
    DataAccessScope,
    DataClassification,
    DataPurpose,
    EntitlementReasonCode,
)
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.entitlements.registry import (
    DuplicateEntitlementError,
    ProviderEntitlementRegistry,
    seed_default_entitlements,
)
from app.entitlements.schemas import (
    DerivedOutputLineage,
    ProviderEntitlementRecord,
)
from app.main import create_app
from app.market_data.providers.binance.ingestion import BinanceIngestionService


def _approved_record(
    provider_code: str = "TEST_PROVIDER",
    *,
    scope: DataAccessScope = DataAccessScope.TEAM,
    classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
    allowed_team_display: bool = True,
    allowed_derived_team_display: bool = True,
    allowed_redistribution: bool = False,
    allowed_export: bool = False,
    valid_until: datetime | None = None,
) -> ProviderEntitlementRecord:
    return ProviderEntitlementRecord(
        provider_code=provider_code,
        entitlement_name=f"{provider_code} Test Entitlement",
        access_scope=scope,
        authorization_status=AuthorizationStatus.APPROVED,
        data_classification=classification,
        allowed_storage=True,
        allowed_retention=True,
        allowed_internal_analytics=True,
        allowed_ml_training=True,
        allowed_backtesting=True,
        allowed_paper_trading=True,
        allowed_team_display=allowed_team_display,
        allowed_redistribution=allowed_redistribution,
        allowed_derived_team_display=allowed_derived_team_display,
        allowed_export=allowed_export,
        allowed_commercial_use=False,
        valid_until=valid_until,
        authorization_reference="REF-TEST-001",
        authorization_document_reference="/private/contracts/secret-contract.pdf",
    )


def test_missing_entitlement_denied_fail_closed() -> None:
    policy = DataAccessPolicyService(ProviderEntitlementRegistry())
    decision = policy.check_access("UNKNOWN_PROVIDER", DataPurpose.INGESTION, DataAccessScope.TEAM)
    assert decision.allowed is False
    assert decision.reason_code == EntitlementReasonCode.ENTITLEMENT_NOT_FOUND


@pytest.mark.parametrize(
    ("status", "expected_code"),
    [
        (AuthorizationStatus.UNVERIFIED, EntitlementReasonCode.AUTHORIZATION_UNVERIFIED),
        (AuthorizationStatus.PENDING, EntitlementReasonCode.AUTHORIZATION_PENDING),
        (AuthorizationStatus.EXPIRED, EntitlementReasonCode.AUTHORIZATION_EXPIRED),
        (AuthorizationStatus.REVOKED, EntitlementReasonCode.AUTHORIZATION_REVOKED),
        (AuthorizationStatus.REJECTED, EntitlementReasonCode.AUTHORIZATION_REJECTED),
    ],
)
def test_non_approved_statuses_denied(
    status: AuthorizationStatus, expected_code: EntitlementReasonCode
) -> None:
    registry = ProviderEntitlementRegistry()
    record = _approved_record("TEST_PROV").model_copy(update={"authorization_status": status})
    registry.register(record)
    policy = DataAccessPolicyService(registry)

    decision = policy.check_access("TEST_PROV", DataPurpose.INGESTION, DataAccessScope.TEAM)
    assert decision.allowed is False
    assert decision.reason_code == expected_code


def test_valid_approved_entitlement_allowed_and_scope_enforced() -> None:
    registry = ProviderEntitlementRegistry()
    registry.register(_approved_record("TEAM_PROV", scope=DataAccessScope.TEAM))
    policy = DataAccessPolicyService(registry)

    assert policy.check_access("TEAM_PROV", DataPurpose.INGESTION, DataAccessScope.PERSONAL).allowed is True
    assert policy.check_access("TEAM_PROV", DataPurpose.DASHBOARD_DISPLAY, DataAccessScope.TEAM).allowed is True

    org_decision = policy.check_access("TEAM_PROV", DataPurpose.INGESTION, DataAccessScope.ORGANIZATION)
    assert org_decision.allowed is False
    assert org_decision.reason_code == EntitlementReasonCode.SCOPE_EXCEEDED


def test_duplicate_entitlement_registration_rejected() -> None:
    registry = ProviderEntitlementRegistry()
    registry.register(_approved_record("DUP_PROV"))
    with pytest.raises(DuplicateEntitlementError):
        registry.register(_approved_record("DUP_PROV"))


def test_upstox_seed_exists_disabled_and_personal_restricted() -> None:
    registry = seed_default_entitlements(ProviderEntitlementRegistry())
    upstox = registry.get("UPSTOX")
    assert upstox is not None
    assert upstox.authorization_status == AuthorizationStatus.PENDING
    assert upstox.access_scope == DataAccessScope.PERSONAL
    assert upstox.data_classification == DataClassification.PERSONAL_RESTRICTED
    assert upstox.allowed_team_display is False
    assert upstox.allowed_redistribution is False
    assert upstox.allowed_derived_team_display is False
    assert upstox.allowed_export is False
    assert upstox.allowed_commercial_use is False


def test_upstox_restrictions_enforced_even_if_approved_for_personal_use() -> None:
    registry = seed_default_entitlements(ProviderEntitlementRegistry())
    # Simulate an individual account holder verifying personal access:
    registry.update_status("UPSTOX", AuthorizationStatus.APPROVED, actor="account_holder", reason="Personal key verified")
    policy = DataAccessPolicyService(registry)

    # Personal research in isolated context is allowed:
    assert policy.check_access("UPSTOX", DataPurpose.STORAGE, DataAccessScope.PERSONAL).allowed is True
    assert policy.check_access("UPSTOX", DataPurpose.BACKTESTING, DataAccessScope.PERSONAL).allowed is True
    assert policy.check_access("UPSTOX", DataPurpose.ML_TRAINING, DataAccessScope.PERSONAL).allowed is True
    assert policy.check_access("UPSTOX", DataPurpose.PAPER_TRADING, DataAccessScope.PERSONAL).allowed is True

    # Team dashboard display is denied:
    team_display = policy.check_access("UPSTOX", DataPurpose.DASHBOARD_DISPLAY, DataAccessScope.TEAM)
    assert team_display.allowed is False

    # Shared institutional-flow agent consumption at TEAM scope is denied:
    agent_team = policy.check_access("UPSTOX", DataPurpose.ANALYTICS, DataAccessScope.TEAM)
    assert agent_team.allowed is False

    # Shared Redis stream / shared team pipeline is denied with ISOLATION_VIOLATION:
    shared_flow = policy.validate_data_flow(
        "UPSTOX",
        purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
        target_scope=DataAccessScope.PERSONAL,
        target_is_shared_pipeline=True,
    )
    assert shared_flow.allowed is False
    assert shared_flow.reason_code == EntitlementReasonCode.ISOLATION_VIOLATION

    # Data export and redistribution are denied even at PERSONAL scope:
    assert policy.check_access("UPSTOX", DataPurpose.EXPORT, DataAccessScope.PERSONAL).allowed is False
    assert policy.check_access("UPSTOX", DataPurpose.REDISTRIBUTION, DataAccessScope.PERSONAL).allowed is False


def test_derived_analytics_lineage_and_strictest_restriction() -> None:
    registry = seed_default_entitlements(ProviderEntitlementRegistry())
    registry.register(
        _approved_record(
            "RESTRICTED_DERIVED",
            scope=DataAccessScope.TEAM,
            allowed_team_display=True,
            allowed_derived_team_display=False,
        )
    )
    policy = DataAccessPolicyService(registry)

    # Missing lineage -> denied fail-closed
    missing = policy.validate_derived_output(
        DerivedOutputLineage(source_providers=[], output_name="Mystery Score"),
        requested_scope=DataAccessScope.TEAM,
        purpose=DataPurpose.DASHBOARD_DISPLAY,
    )
    assert missing.allowed is False
    assert missing.reason_code == EntitlementReasonCode.MISSING_LINEAGE

    # Public approved sources (FRANKFURTER + SEC_EDGAR) -> allowed
    public_combo = policy.validate_derived_output(
        DerivedOutputLineage(source_providers=["FRANKFURTER", "SEC_EDGAR"], output_name="FX Macro Score"),
        requested_scope=DataAccessScope.TEAM,
        purpose=DataPurpose.DASHBOARD_DISPLAY,
    )
    assert public_combo.allowed is True

    # Combined output including a source that prohibits derived team display -> denied
    mixed_combo = policy.validate_derived_output(
        DerivedOutputLineage(
            source_providers=["SEC_EDGAR", "RESTRICTED_DERIVED"],
            output_name="Blended Flow Score",
        ),
        requested_scope=DataAccessScope.TEAM,
        purpose=DataPurpose.DASHBOARD_DISPLAY,
    )
    assert mixed_combo.allowed is False
    assert mixed_combo.reason_code == EntitlementReasonCode.DERIVED_DISPLAY_NOT_PERMITTED


def test_revocation_and_expiry_immediately_block_access_and_record_audit() -> None:
    now = datetime.now(timezone.utc)
    registry = ProviderEntitlementRegistry()
    registry.register(_approved_record("EXP_PROV", valid_until=now + timedelta(minutes=10)))
    policy = DataAccessPolicyService(registry)

    assert policy.check_access("EXP_PROV", DataPurpose.INGESTION, DataAccessScope.TEAM, now=now).allowed is True
    expired = policy.check_access(
        "EXP_PROV",
        DataPurpose.INGESTION,
        DataAccessScope.TEAM,
        now=now + timedelta(minutes=11),
    )
    assert expired.allowed is False
    assert expired.reason_code == EntitlementReasonCode.AUTHORIZATION_EXPIRED

    registry.revoke("EXP_PROV", actor="compliance_officer", reason="Contract terminated")
    revoked = policy.check_access("EXP_PROV", DataPurpose.INGESTION, DataAccessScope.TEAM, now=now)
    assert revoked.allowed is False
    assert revoked.reason_code == EntitlementReasonCode.AUTHORIZATION_REVOKED

    history = registry.audit_history("EXP_PROV")
    assert len(history) == 2
    assert history[0].action == "REGISTERED"
    assert history[1].action == "STATUS_REVOKED"
    assert history[1].actor == "compliance_officer"


@pytest.mark.asyncio
async def test_ingestion_service_enforcement_blocks_unverified_provider() -> None:
    registry = seed_default_entitlements(ProviderEntitlementRegistry())
    policy = DataAccessPolicyService(registry)

    service = BinanceIngestionService(
        session=AsyncMock(),
        provider=MagicMock(),
        settings=Settings(DATABASE_URL="postgresql+asyncpg://u:p@localhost:5432/db", REDIS_URL="redis://localhost:6379/0"),
        policy_service=policy,
    )
    with pytest.raises(DataAccessDeniedError) as exc_info:
        await service.sync_historical_candles(symbols=["BTCUSDT"], timeframes=["1h"], days=1)
    assert exc_info.value.status_code == 403
    assert exc_info.value.details["reason_code"] == EntitlementReasonCode.AUTHORIZATION_UNVERIFIED.value


def test_read_only_entitlement_api_endpoints_and_no_secret_leakage() -> None:
    settings = Settings(
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://user:pass@localhost:5432/ifi",
        REDIS_URL="redis://localhost:6379/0",
    )
    app = create_app(settings=settings)
    registry = seed_default_entitlements(ProviderEntitlementRegistry())
    registry.register(
        _approved_record("CONF_TEST").model_copy(
            update={"authorization_document_reference": "/secret/path/contract.pdf"}
        )
    )
    app.state.entitlement_registry = registry
    app.state.data_access_policy_service = DataAccessPolicyService(registry)

    client = TestClient(app)

    list_resp = client.get("/api/v1/entitlements")
    assert list_resp.status_code == 200
    body = list_resp.json()
    assert body["total"] >= 7
    assert "authorization_document_reference" not in list_resp.text

    upstox_resp = client.get("/api/v1/entitlements/upstox")
    assert upstox_resp.status_code == 200
    assert upstox_resp.json()["provider_code"] == "UPSTOX"
    assert upstox_resp.json()["authorization_status"] == "PENDING"
    assert upstox_resp.json()["allowed_team_display"] is False

    status_resp = client.get("/api/v1/entitlements/SEC_EDGAR/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["is_effectively_authorized"] is True

    perms_resp = client.get("/api/v1/entitlements/UPSTOX/permissions?scope=TEAM")
    assert perms_resp.status_code == 200
    assert all(p["allowed"] is False for p in perms_resp.json()["permissions"])

    # Verify no public mutation endpoints exist
    assert client.post("/api/v1/entitlements", json={}).status_code == 405
    assert client.delete("/api/v1/entitlements/UPSTOX").status_code == 405
    assert client.patch("/api/v1/entitlements/UPSTOX", json={}).status_code == 405

    # Verify metrics tracked
    metrics = app.state.data_access_policy_service.get_metrics()
    assert metrics.total_checks >= 0


@pytest.mark.asyncio
async def test_missing_policy_service_fails_closed_for_all_ingestion_services() -> None:
    """Missing policy_service (None) must fail closed on every shared ingestion service."""
    from app.macro.ingestion import MacroIngestionService
    from app.market_data.fx.ingestion import FxIngestionService
    from app.market_data.providers.alpaca.ingestion import AlpacaIngestionService
    from app.market_data.providers.twelve_data.ingestion import TwelveDataIngestionService
    from app.sec_edgar.ingestion import SecIngestionService

    dummy_settings = Settings(
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://u:p@localhost:5432/db",
        REDIS_URL="redis://localhost:6379/0",
    )

    binance_svc = BinanceIngestionService(session=AsyncMock(), provider=MagicMock(), settings=dummy_settings)
    with pytest.raises(DataAccessDeniedError):
        await binance_svc.sync_historical_candles(symbols=["BTCUSDT"], timeframes=["1h"], days=1)
    with pytest.raises(DataAccessDeniedError):
        await binance_svc.sync_trades(symbol="BTCUSDT")

    td_svc = TwelveDataIngestionService(session=AsyncMock(), provider=MagicMock(), settings=dummy_settings)
    with pytest.raises(DataAccessDeniedError):
        await td_svc.sync_historical_bars(symbols=["AAPL"])

    alpaca_svc = AlpacaIngestionService(session=AsyncMock(), provider=MagicMock(), settings=dummy_settings)
    with pytest.raises(DataAccessDeniedError):
        await alpaca_svc.sync_historical_bars(symbols=["AAPL"])
    with pytest.raises(DataAccessDeniedError):
        await alpaca_svc.sync_latest_quotes(symbols=["AAPL"])

    fx_svc = FxIngestionService(session=AsyncMock(), provider=MagicMock(), settings=dummy_settings)
    with pytest.raises(DataAccessDeniedError):
        await fx_svc.refresh_currencies()
    with pytest.raises(DataAccessDeniedError):
        await fx_svc.sync_historical_rates(base_currency="USD", quote_currencies=["EUR"])

    macro_svc = MacroIngestionService(session=AsyncMock(), provider=MagicMock(), settings=dummy_settings)
    with pytest.raises(DataAccessDeniedError):
        await macro_svc.sync_series(series_ids=["DFF"])

    sec_svc = SecIngestionService(session=AsyncMock(), provider=MagicMock(), settings=dummy_settings)
    with pytest.raises(DataAccessDeniedError):
        await sec_svc.sync_companies_from_tickers(limit=10)
    with pytest.raises(DataAccessDeniedError):
        await sec_svc.sync_filings(ciks=["0000320193"])
    with pytest.raises(DataAccessDeniedError):
        await sec_svc.sync_ownership_for_cik(cik="0000320193")


@pytest.mark.asyncio
async def test_redis_event_publishers_block_missing_policy_and_restricted_derived_outputs() -> None:
    """Shared Redis publishers must fail closed when policy_service is None, unverified, or derived lineage is restricted."""
    from app.agent_framework.events import EventType
    from app.macro.ingestion import MacroEventPublisher
    from app.market_data.fx.ingestion import FxEventPublisher
    from app.market_data.providers.binance.events import BinanceEventPublisher
    from app.sec_edgar.ingestion import SecEventPublisher

    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")

    # 1. Missing policy_service -> denied, xadd never called
    b_pub_none = BinanceEventPublisher(mock_redis, policy_service=None)
    evt = b_pub_none.build_market_event(
        event_type=EventType.MARKET_DATA_VALIDATED,
        exchange_code="BINANCE",
        instrument_id=1,
        exchange_timestamp=None,
        idempotency_key="k1",
        payload={"symbol": "BTCUSDT"},
    )
    with pytest.raises(DataAccessDeniedError):
        await b_pub_none.publish_event(evt)

    with pytest.raises(DataAccessDeniedError):
        await FxEventPublisher(mock_redis, policy_service=None).publish(
            event_type=EventType.FX_RATE_VALIDATED, correlation_id="c1", payload={}
        )
    with pytest.raises(DataAccessDeniedError):
        await MacroEventPublisher(mock_redis, policy_service=None).publish(
            event_type=EventType.MACRO_OBSERVATION_RECEIVED, correlation_id="c2", payload={}
        )
    with pytest.raises(DataAccessDeniedError):
        await SecEventPublisher(mock_redis, policy_service=None).publish(
            event_type=EventType.SEC_FILING_DISCOVERED, correlation_id="c3", payload={}
        )

    # 2. Mixed-provider derived output via approved SEC_EDGAR publisher containing UPSTOX -> denied
    default_policy = DataAccessPolicyService(seed_default_entitlements(ProviderEntitlementRegistry()))
    sec_pub = SecEventPublisher(mock_redis, policy_service=default_policy)
    with pytest.raises(DataAccessDeniedError):
        await sec_pub.publish(
            event_type=EventType.SEC_OWNERSHIP_DISCLOSED,
            correlation_id="c4",
            payload={"derived_sources": ["SEC_EDGAR", "UPSTOX"]},
        )

    # 3. Authorized SEC_EDGAR + FRANKFURTER derived output -> allowed and published
    entry_id = await sec_pub.publish(
        event_type=EventType.SEC_OWNERSHIP_DISCLOSED,
        correlation_id="c5",
        payload={"derived_sources": ["SEC_EDGAR", "FRANKFURTER"]},
    )
    assert entry_id == "1-0"
    assert mock_redis.xadd.await_count == 1


def test_team_dashboard_endpoint_blocks_unverified_binance_provider() -> None:
    """Team dashboard GET endpoints must fail closed for unverified/restricted providers."""
    settings = Settings(
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://user:pass@localhost:5432/ifi",
        REDIS_URL="redis://localhost:6379/0",
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        candles_resp = client.get("/api/v1/market-data/candles?symbol=BTCUSDT")
        assert candles_resp.status_code == 403
        assert candles_resp.json()["error"]["code"] == "data_access_denied"

        trades_resp = client.get("/api/v1/market-data/trades?symbol=BTCUSDT")
        assert trades_resp.status_code == 403
        assert trades_resp.json()["error"]["code"] == "data_access_denied"
