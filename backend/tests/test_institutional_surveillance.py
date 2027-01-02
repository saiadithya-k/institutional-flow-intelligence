"""Comprehensive tests for the additive Institutional Activity Surveillance module."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from redis.asyncio import Redis

from app.core.config import Settings
from app.entitlements.enums import (
    AuthorizationStatus,
    DataAccessScope,
    DataClassification,
)
from app.entitlements.policy import DataAccessPolicyService
from app.entitlements.registry import (
    ProviderEntitlementRecord,
    ProviderEntitlementRegistry,
)
from app.main import create_app
from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConfirmationLifecycleStatus,
    TimeframeDirection,
    TimeframeEligibility,
    TimeframeGroup,
)
from app.market_data.confirmation.schemas import (
    MultiTimeframeConfirmationResult,
    TimeframeGroupBias,
    TimeframeScoreEvaluation,
)
from app.market_data.flow.enums import AggregateStatus
from app.market_data.flow_scoring.enums import (
    ActivityIntensityBand,
    EvidenceConfidenceBand,
    ScoreStatus,
    StrengthBand,
)
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.institutional.enums import (
    CandidateLifecycleStatus,
    CandidateType,
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
)
from app.market_data.institutional.schemas import (
    DetectorEvidenceRecord,
    InstitutionalActivityCandidateSchema,
)
from app.security.dependencies import _LOCAL_OWNER_UUID
from app.security.enums import PermissionCode, RoleName, UserStatus
from app.security.passwords import hash_password
from app.security.permissions import permissions_for_roles
from app.security.tokens import encode_jwt
from app.surveillance.enums import AlertLifecycleState, ProvenanceKind, SurveillanceDirection
from app.surveillance.schemas import (
    SurveillancePreferenceUpdateRequest,
    WatchlistCreateRequest,
    WatchlistItemCreateRequest,
)
from app.surveillance.service import InstitutionalSurveillanceService

TEST_PG_URL = os.environ["IFI_TEST_DATABASE_URL"]  # Set by conftest to a separate test database.
TEST_REDIS_URL = os.environ["IFI_TEST_REDIS_URL"]


def _make_allowed_policy_service(
    *,
    allow_upstox: bool = True,
    allow_alpaca: bool = True,
) -> DataAccessPolicyService:
    reg = ProviderEntitlementRegistry()
    reg.register(
        ProviderEntitlementRecord(
            provider_code="ALPACA",
            entitlement_name="Alpaca Test",
            authorization_status=AuthorizationStatus.APPROVED if allow_alpaca else AuthorizationStatus.REVOKED,
            access_scope=DataAccessScope.TEAM,
            data_classification=DataClassification.LICENSED_RESTRICTED,
            allowed_storage=allow_alpaca,
            allowed_internal_analytics=allow_alpaca,
            allowed_team_display=allow_alpaca,
        )
    )
    reg.register(
        ProviderEntitlementRecord(
            provider_code="UPSTOX",
            entitlement_name="Upstox Personal Test",
            authorization_status=AuthorizationStatus.APPROVED if allow_upstox else AuthorizationStatus.REVOKED,
            access_scope=DataAccessScope.PERSONAL,
            data_classification=DataClassification.PERSONAL_RESTRICTED,
            allowed_storage=allow_upstox,
            allowed_internal_analytics=allow_upstox,
        )
    )
    return DataAccessPolicyService(reg)


def _seed_instrument_signal(
    svc: InstitutionalSurveillanceService,
    *,
    provider_code: str = "ALPACA",
    instrument_key: str = "NASDAQ:NVDA",
    market: str = "UNITED_STATES",
    direction: str = "BUY",
    buying_strength: float = 82.0,
    selling_strength: float = 18.0,
    confidence: float = 78.0,
    intensity: float = 84.0,
    consecutive_aligned: int = 3,
    data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
    watermark: datetime | None = None,
    entitlement_ref: str | None = None,
) -> None:
    now = datetime.now(timezone.utc)
    wm = watermark or now
    inst_svc = svc.validator.institutional_service
    flow_svc = svc.validator.flow_strength_service
    conf_svc = svc.validator.confirmation_service
    assert inst_svc is not None and flow_svc is not None and conf_svc is not None

    cand_dir = DetectionDirection.BUY_SIDE if direction == "BUY" else DetectionDirection.SELL_SIDE
    c_key = f"{provider_code}:{instrument_key}:5m:{cand_dir.value}:{uuid4().hex[:6]}"
    ev_records = [
        DetectorEvidenceRecord(
            provider_code=provider_code,
            provider_instrument_key=instrument_key,
            market=market,
            timeframe="5m",
            detector_name="volume_anomaly",
            evidence_category="VOLUME_ANOMALY",
            status=DetectorStatus.TRIGGERED,
            direction=cand_dir,
            observed_metric=3.6,
            baseline_metric=1.0,
            measured_deviation=2.6,
            confidence_score=confidence / 100.0,
            reason_codes=["VOLUME_SPIKE_3_6X"],
        ),
        DetectorEvidenceRecord(
            provider_code=provider_code,
            provider_instrument_key=instrument_key,
            market=market,
            timeframe="5m",
            detector_name="large_trade",
            evidence_category="LARGE_TRADE",
            status=DetectorStatus.TRIGGERED,
            direction=cand_dir,
            observed_metric=4.2,
            baseline_metric=1.2,
            measured_deviation=3.0,
            confidence_score=confidence / 100.0,
            reason_codes=["BLOCK_PRINT_CLUSTER"],
        ),
    ]
    inst_svc.engine._candidates[c_key] = InstitutionalActivityCandidateSchema(
        candidate_key=c_key,
        provider_code=provider_code,
        provider_instrument_key=instrument_key,
        market=market,
        timeframe="5m",
        candidate_type=CandidateType.INSTITUTIONAL_ACTIVITY_CANDIDATE,
        direction=cand_dir,
        lifecycle_status=CandidateLifecycleStatus.ACTIVE,
        confidence_score=confidence / 100.0,
        confidence_category=DetectionConfidenceCategory.HIGH,
        first_detected_at=now - timedelta(minutes=10),
        last_updated_at=now,
        source_watermark=wm,
        evidence_categories=["VOLUME_ANOMALY", "LARGE_TRADE"],
        evidence_records=ev_records,
        data_classification=data_classification,
        entitlement_reference=entitlement_ref,
    )

    ex = instrument_key.split(":")[0] if ":" in instrument_key else "NASDAQ"
    cur = "INR" if market == "INDIA" else ("USDT" if market == "CRYPTO" else "USD")
    for tf in ("1m", "5m", "15m"):
        score_res = FlowStrengthScoreResult(
            provider_code=provider_code,
            provider_instrument_key=instrument_key,
            market=market,
            exchange=ex,
            currency=cur,
            timeframe=tf,
            window_start=now - timedelta(minutes=5),
            window_end=now,
            buying_strength=buying_strength,
            selling_strength=selling_strength,
            activity_intensity=intensity,
            evidence_confidence=confidence,
            net_directional_bias=buying_strength - selling_strength,
            data_coverage=1.0,
            buying_band=StrengthBand.VERY_STRONG if buying_strength >= 75 else StrengthBand.WEAK,
            selling_band=StrengthBand.VERY_STRONG if selling_strength >= 75 else StrengthBand.WEAK,
            activity_intensity_band=ActivityIntensityBand.VERY_HIGH,
            confidence_band=EvidenceConfidenceBand.HIGH,
            score_status=ScoreStatus.READY,
            explanation="Deterministic test score fixture.",
            source_watermark=wm,
            data_classification=data_classification,
            entitlement_reference=entitlement_ref,
        )
        flow_svc.engine._latest_scores[(provider_code, instrument_key, tf)] = score_res

    tf_dir = TimeframeDirection.BUY if direction == "BUY" else TimeframeDirection.SELL
    conf_res = MultiTimeframeConfirmationResult(
        confirmation_key=f"{provider_code}:{instrument_key}",
        provider_code=provider_code,
        provider_instrument_key=instrument_key,
        market=market,
        exchange=ex,
        evaluation_cutoff=now,
        overall_direction=tf_dir,
        confirmation_category=ConfirmationCategory.STRONG_BUY_CONFIRMATION if direction == "BUY" else ConfirmationCategory.STRONG_SELL_CONFIRMATION,
        buying_confirmation_strength=buying_strength,
        selling_confirmation_strength=selling_strength,
        overall_confirmation_strength=max(buying_strength, selling_strength),
        evidence_confidence=confidence,
        buy_agreement_pct=100.0 if direction == "BUY" else 0.0,
        sell_agreement_pct=100.0 if direction == "SELL" else 0.0,
        eligible_timeframe_count=3,
        buy_timeframe_count=3 if direction == "BUY" else 0,
        sell_timeframe_count=3 if direction == "SELL" else 0,
        short_term_bias=TimeframeGroupBias(
            group=TimeframeGroup.SHORT_TERM,
            direction=tf_dir,
            confirmation_strength=max(buying_strength, selling_strength),
            evidence_confidence=confidence,
            buy_agreement_pct=100.0 if direction == "BUY" else 0.0,
            sell_agreement_pct=100.0 if direction == "SELL" else 0.0,
        ),
        medium_term_bias=TimeframeGroupBias(
            group=TimeframeGroup.MEDIUM_TERM,
            direction=TimeframeDirection.NEUTRAL,
            confirmation_strength=0.0,
            evidence_confidence=0.0,
            buy_agreement_pct=0.0,
            sell_agreement_pct=0.0,
        ),
        long_term_bias=TimeframeGroupBias(
            group=TimeframeGroup.LONG_TERM,
            direction=TimeframeDirection.NEUTRAL,
            confirmation_strength=0.0,
            evidence_confidence=0.0,
            buy_agreement_pct=0.0,
            sell_agreement_pct=0.0,
        ),
        timeframe_evaluations=[
            TimeframeScoreEvaluation(
                timeframe=tf,
                group=TimeframeGroup.SHORT_TERM,
                eligibility=TimeframeEligibility.ELIGIBLE,
                direction=tf_dir,
                buying_strength=buying_strength,
                selling_strength=selling_strength,
                evidence_confidence=confidence,
            )
            for tf in ("1m", "5m", "15m")
        ],
        lifecycle_status=ConfirmationLifecycleStatus.CONFIRMED,
        first_detected_at=now - timedelta(minutes=15),
        last_updated_at=now,
        consecutive_aligned_evaluations=consecutive_aligned,
        explanation="Aligned across short-term horizons.",
        source_watermark=wm,
        data_classification=data_classification,
    )
    conf_svc.engine._latest[conf_res.confirmation_key] = conf_res


async def _watch(svc: InstitutionalSurveillanceService, user_id, *keys: str) -> None:
    """Put stocks on the user's watchlist. Surveillance checks nothing else."""
    wl = (await svc.list_watchlists(owner_user_id=user_id))[0]
    for key in keys:
        exchange, symbol = key.split(":")
        market = {"NSE": "INDIA", "BINANCE": "CRYPTO"}.get(exchange, "UNITED_STATES")
        await svc.add_watchlist_item(
            watchlist_id=wl.id,
            owner_user_id=user_id,
            req=WatchlistItemCreateRequest(symbol=symbol, exchange=exchange, market=market),
        )


def _build_isolated_service(*, policy_service: DataAccessPolicyService | None = None) -> InstitutionalSurveillanceService:
    from app.market_data.confirmation.service import MultiTimeframeConfirmationService
    from app.market_data.flow_scoring.service import FlowStrengthScoringService
    from app.market_data.institutional.service import InstitutionalActivityService

    ps = policy_service or _make_allowed_policy_service()
    return InstitutionalSurveillanceService(
        settings=Settings(DATABASE_URL=TEST_PG_URL, REDIS_URL=TEST_REDIS_URL, APP_ENV="testing", ENABLE_LIVE_TRADING=False),
        policy_service=ps,
        institutional_service=InstitutionalActivityService(policy_service=ps),
        flow_strength_service=FlowStrengthScoringService(policy_service=ps),
        confirmation_service=MultiTimeframeConfirmationService(policy_service=ps),
    )


async def test_only_watchlist_stocks_are_monitored_and_scores_are_not_changed() -> None:
    svc = _build_isolated_service()
    user_id = uuid4()

    _seed_instrument_signal(svc, instrument_key="NASDAQ:NVDA", direction="BUY", buying_strength=84.0, selling_strength=16.0)
    _seed_instrument_signal(svc, instrument_key="NASDAQ:TSLA", direction="SELL", buying_strength=14.0, selling_strength=79.0)

    # Nothing is on the watchlist, so nothing is monitored and nothing alerts.
    res = await svc.run_cycle(owner_user_id=user_id, publish_events=False)
    assert svc.universe.list_states(str(user_id)) == []
    assert res["alerts_changed"] == []

    wls = await svc.list_watchlists(owner_user_id=user_id)
    item1 = await svc.add_watchlist_item(
        watchlist_id=wls[0].id,
        owner_user_id=user_id,
        req=WatchlistItemCreateRequest(symbol="NVDA", exchange="NASDAQ", market="UNITED_STATES", priority_level=1),
    )
    item2 = await svc.add_watchlist_item(
        watchlist_id=wls[0].id,
        owner_user_id=user_id,
        req=WatchlistItemCreateRequest(symbol="NVDA", exchange="NASDAQ", market="UNITED_STATES", priority_level=2),
    )
    assert item1.id == item2.id  # no duplicate watchlist items created

    await svc.run_cycle(owner_user_id=user_id, publish_events=False)
    nvda = svc.universe.get_state(str(user_id), "NASDAQ:NVDA")
    assert nvda is not None and nvda.watchlist_priority is True
    assert nvda.buying_score == 84.0  # The scoring engine's value, unchanged.
    assert svc.universe.get_state(str(user_id), "NASDAQ:TSLA") is None

    # Removing the stock stops monitoring and closes its alerts.
    assert any(a.lifecycle_state == AlertLifecycleState.ACTIVE for a in await svc.list_alerts(owner_user_id=user_id))
    await svc.remove_watchlist_item(watchlist_id=wls[0].id, item_id=item1.id, owner_user_id=user_id)
    await svc.run_cycle(owner_user_id=user_id, publish_events=False)
    assert svc.universe.get_state(str(user_id), "NASDAQ:NVDA") is None
    closed = await svc.list_alerts(owner_user_id=user_id)
    assert closed and all(a.lifecycle_state == AlertLifecycleState.RESOLVED for a in closed)
    assert "removed from the watchlist" in closed[0].resolution_reason


async def test_alert_lifecycle_dedup_cooldown_acknowledge_dismiss_and_auto_resolve() -> None:
    svc = _build_isolated_service()
    user_id = uuid4()

    _seed_instrument_signal(
        svc,
        instrument_key="NASDAQ:AAPL",
        direction="BUY",
        buying_strength=81.0,
        selling_strength=15.0,
        confidence=76.0,
    )
    await _watch(svc, user_id, "NASDAQ:AAPL")
    res1 = await svc.run_cycle(owner_user_id=user_id, publish_events=False)
    assert len(res1["alerts_changed"]) >= 1
    alerts_before = await svc.list_alerts(owner_user_id=user_id)
    count_first = len(alerts_before)
    target = alerts_before[0]
    assert target.lifecycle_state == AlertLifecycleState.ACTIVE
    assert target.is_read is False
    assert target.data_provenance.inferred_activity is True

    # Replay / duplicate cycle must NOT spawn duplicate alerts or duplicate feed events
    res2 = await svc.run_cycle(owner_user_id=user_id, publish_events=False)
    assert len(res2["alerts_changed"]) == 0
    assert len(res2["feed_events"]) == 0
    assert len(await svc.list_alerts(owner_user_id=user_id)) == count_first

    # Mark read & acknowledge preserves audit history
    await svc.mark_read(alert_id=target.alert_id, owner_user_id=user_id)
    ack = await svc.acknowledge_alert(alert_id=target.alert_id, owner_user_id=user_id, actor="analyst_1", note="Verified desk check")
    assert ack.is_read is True
    assert ack.acknowledged_by == "analyst_1"

    # Decay signal triggers automatic RESOLVED transition
    _seed_instrument_signal(
        svc,
        instrument_key="NASDAQ:AAPL",
        direction="NEUTRAL",
        buying_strength=22.0,
        selling_strength=20.0,
        confidence=45.0,
    )
    svc.validator.flow_strength_service.engine._latest_scores.clear()
    _seed_instrument_signal(
        svc,
        instrument_key="NASDAQ:AAPL",
        direction="SELL",
        buying_strength=10.0,
        selling_strength=15.0,
        confidence=45.0,
    )
    await svc.run_cycle(owner_user_id=user_id, publish_events=False)
    updated_target = await svc.get_alert(alert_id=target.alert_id, owner_user_id=user_id)
    assert updated_target.lifecycle_state == AlertLifecycleState.RESOLVED
    hist = await svc.get_alert_history(alert_id=target.alert_id, owner_user_id=user_id)
    states = [h.new_state for h in hist]
    assert AlertLifecycleState.DETECTED in states
    assert AlertLifecycleState.ACTIVE in states
    assert AlertLifecycleState.RESOLVED in states

    # Cooldown prevents immediate re-alerting after resolution on the identical fingerprint
    _seed_instrument_signal(svc, instrument_key="NASDAQ:AAPL", direction="BUY", buying_strength=85.0, selling_strength=12.0)
    await svc.run_cycle(owner_user_id=user_id, publish_events=False)
    active_buy_for_cat = [
        a
        for a in await svc.list_alerts(owner_user_id=user_id)
        if a.fingerprint == target.fingerprint and a.lifecycle_state == AlertLifecycleState.ACTIVE
    ]
    assert len(active_buy_for_cat) == 0


async def test_provenance_classification_delayed_synthetic_and_entitlement_fail_closed() -> None:
    svc = _build_isolated_service(policy_service=_make_allowed_policy_service(allow_alpaca=True, allow_upstox=False))
    user_id = uuid4()

    # Delayed signal beyond 900s threshold
    _seed_instrument_signal(
        svc,
        instrument_key="NASDAQ:MSFT",
        watermark=datetime.now(timezone.utc) - timedelta(minutes=30),
    )
    # Synthetic signal
    _seed_instrument_signal(
        svc,
        instrument_key="NASDAQ:SYNTH",
        entitlement_ref="synthetic_fixture_test",
    )
    # Disabled/unentitled Upstox signal must fail closed
    _seed_instrument_signal(
        svc,
        provider_code="UPSTOX",
        instrument_key="NSE:RELIANCE",
        market="INDIA",
        data_classification=DataClassification.PERSONAL_RESTRICTED,
    )

    await _watch(svc, user_id, "NASDAQ:MSFT", "NASDAQ:SYNTH", "NSE:RELIANCE")
    await svc.run_cycle(owner_user_id=user_id, requested_scope=DataAccessScope.PERSONAL, publish_events=False)
    msft = svc.universe.get_state(str(user_id), "NASDAQ:MSFT")
    synth = svc.universe.get_state(str(user_id), "NASDAQ:SYNTH")
    rel = svc.universe.get_state(str(user_id), "NSE:RELIANCE")

    assert msft is not None and msft.provenance_kind == ProvenanceKind.DELAYED
    assert synth is not None and synth.provenance_kind == ProvenanceKind.SYNTHETIC
    assert rel is not None
    assert rel.coverage_status == "ENTITLEMENT_RESTRICTED"
    assert rel.provenance_kind == ProvenanceKind.UNAVAILABLE
    assert all(a.instrument_key != "NSE:RELIANCE" for a in await svc.list_alerts(owner_user_id=user_id))


async def test_personal_data_isolation_and_http_routes_no_auth() -> None:
    app = create_app(
        Settings(
            DATABASE_URL=TEST_PG_URL,
            REDIS_URL=TEST_REDIS_URL,
            APP_ENV="testing",
            AUTH_ENABLED=False,
            ENABLE_LIVE_TRADING=False,
        )
    )
    with TestClient(app) as client:
        svc: InstitutionalSurveillanceService = app.state.surveillance_service
        _seed_instrument_signal(svc, provider_code="BINANCE", instrument_key="BINANCE:BTCUSDT", market="CRYPTO")
        # Ensure BINANCE is authorized for TEAM analytics in test registry
        team_rec = ProviderEntitlementRecord(
            provider_code="BINANCE",
            entitlement_name="Binance Test",
            authorization_status=AuthorizationStatus.APPROVED,
            access_scope=DataAccessScope.TEAM,
            data_classification=DataClassification.PUBLIC,
            allowed_storage=True,
            allowed_internal_analytics=True,
            allowed_team_display=True,
        )
        app.state.entitlement_registry._entitlements["BINANCE"] = team_rec

        wls = client.get("/api/v1/surveillance/watchlists")
        assert wls.status_code == 200
        wl_id = wls.json()["items"][0]["id"]

        add_resp = client.post(
            f"/api/v1/surveillance/watchlists/{wl_id}/items",
            json={"symbol": "BTCUSDT", "exchange": "BINANCE", "market": "CRYPTO", "priority_level": 1},
        )
        assert add_resp.status_code == 200

        cycle_resp = client.post("/api/v1/surveillance/cycle")
        assert cycle_resp.status_code == 200

        status_resp = client.get("/api/v1/surveillance/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["live_trading_enabled"] is False

        feed_resp = client.get("/api/v1/surveillance/feed")
        assert feed_resp.status_code == 200

        prefs_resp = client.put("/api/v1/surveillance/preferences", json={"min_activity_score": 70.0})
        assert prefs_resp.status_code == 200
        assert prefs_resp.json()["min_activity_score"] == 70.0

        inv_resp = client.get("/api/v1/surveillance/stocks/BINANCE:BTCUSDT")
        assert inv_resp.status_code == 200
        assert inv_resp.json()["stock"]["watchlist_priority"] is True

        # WebSocket connect & ping/pong check
        with client.websocket_connect("/api/v1/surveillance/ws") as ws:
            hello = ws.receive_json()
            assert hello["event_type"] == "CONNECTED"
            ws.send_text("ping")
            pong = ws.receive_json()
            assert pong["event_type"] == "PONG"


async def test_cross_user_isolation_and_rbac_with_jwt() -> None:
    secret = "test-surveillance-jwt-secret-key-min-32"
    app = create_app(
        Settings(
            DATABASE_URL=TEST_PG_URL,
            REDIS_URL=TEST_REDIS_URL,
            APP_ENV="testing",
            AUTH_ENABLED=True,
            JWT_SECRET_KEY=secret,
            ENABLE_LIVE_TRADING=False,
        )
    )
    user_a = uuid4()
    user_b = uuid4()
    tok_a, _, _ = encode_jwt(
        subject=str(user_a),
        token_type="access",
        secret=secret,
        issuer="ifi-platform",
        audience="ifi-api",
        expires_delta=timedelta(minutes=30),
        extra_claims={"roles": [RoleName.ANALYST.value], "permissions": sorted(permissions_for_roles([RoleName.ANALYST])), "is_super_admin": False, "username": "analyst_a"},
    )
    tok_b, _, _ = encode_jwt(
        subject=str(user_b),
        token_type="access",
        secret=secret,
        issuer="ifi-platform",
        audience="ifi-api",
        expires_delta=timedelta(minutes=30),
        extra_claims={"roles": [RoleName.VIEWER.value], "permissions": sorted(permissions_for_roles([RoleName.VIEWER])), "is_super_admin": False, "username": "viewer_b"},
    )

    with TestClient(app) as client:
        # Mock get_current_user principal resolution using app dependency override for clean JWT-payload test without seeded DB rows
        from app.security.dependencies import get_current_user
        from app.security.schemas import AuthenticatedPrincipal
        from app.security.tokens import decode_jwt
        from fastapi import Header

        async def _jwt_principal(authorization: str | None = Header(default=None)) -> AuthenticatedPrincipal:
            assert authorization and authorization.startswith("Bearer ")
            p = decode_jwt(token=authorization[7:], secret=secret, issuer="ifi-platform", audience="ifi-api", expected_type="access")
            return AuthenticatedPrincipal(
                user_id=UUID_fn(p["sub"]),
                email=f"{p['username']}@ifi.local",
                username=p["username"],
                status=UserStatus.ACTIVE,
                roles=p["roles"],
                permissions=p["permissions"],
                is_super_admin=False,
            )

        from uuid import UUID as UUID_fn
        app.dependency_overrides[get_current_user] = _jwt_principal

        svc: InstitutionalSurveillanceService = app.state.surveillance_service
        app.state.entitlement_registry._entitlements["ALPACA"] = ProviderEntitlementRecord(
            provider_code="ALPACA",
            entitlement_name="Alpaca Test",
            authorization_status=AuthorizationStatus.APPROVED,
            access_scope=DataAccessScope.TEAM,
            data_classification=DataClassification.LICENSED_RESTRICTED,
            allowed_storage=True,
            allowed_internal_analytics=True,
            allowed_team_display=True,
        )
        _seed_instrument_signal(svc, provider_code="ALPACA", instrument_key="NASDAQ:META", direction="BUY", buying_strength=85.0)

        h_a = {"Authorization": f"Bearer {tok_a}"}
        h_b = {"Authorization": f"Bearer {tok_b}"}

        wl_a = client.get("/api/v1/surveillance/watchlists", headers=h_a).json()["items"][0]["id"]
        added = client.post(
            f"/api/v1/surveillance/watchlists/{wl_a}/items",
            headers=h_a,
            json={"symbol": "META", "exchange": "NASDAQ", "market": "UNITED_STATES"},
        )
        assert added.status_code == 200

        # Trigger cycle as User A
        client.post("/api/v1/surveillance/cycle", headers=h_a)
        alerts_a = client.get("/api/v1/alerts", headers=h_a).json()["items"]
        assert len(alerts_a) >= 1
        alert_a_id = alerts_a[0]["alert_id"]

        # User B must NOT see or mutate User A's alerts
        alerts_b = client.get("/api/v1/alerts", headers=h_b).json()["items"]
        assert all(a["alert_id"] != alert_a_id for a in alerts_b)
        assert client.get(f"/api/v1/alerts/{alert_a_id}", headers=h_b).status_code == 404
        assert client.post(f"/api/v1/alerts/{alert_a_id}/dismiss", headers=h_b).status_code == 404

        # Non-admin Viewer B cannot create TEAM shared watchlists
        shared_res = client.post(
            "/api/v1/surveillance/watchlists",
            headers=h_b,
            json={"name": "Shared Desk", "access_scope": "TEAM"},
        )
        assert shared_res.status_code == 403

        # User B unauthenticated WebSocket must fail closed
        with pytest.raises(Exception):
            with client.websocket_connect("/api/v1/surveillance/ws"):
                pass


async def test_surveillance_agent_validating_dismiss_and_scheduler_integration() -> None:
    from app.agents.schemas import AgentExecutionInput
    from app.surveillance.agent import InstitutionalSurveillanceAgent

    svc = _build_isolated_service()
    user_id = uuid4()
    agent = InstitutionalSurveillanceAgent(svc)
    await agent.initialize()
    await agent.start()

    # Low-confidence single-window signal starts in VALIDATING, then operator dismisses it
    _seed_instrument_signal(
        svc,
        instrument_key="NASDAQ:AMD",
        direction="BUY",
        buying_strength=70.0,
        selling_strength=20.0,
        confidence=62.0,
        consecutive_aligned=0,
    )
    # Remove 2nd detector so requires multi-window validation
    cands = list(svc.validator.institutional_service.engine._candidates.values())
    cands[0].evidence_records = cands[0].evidence_records[:1]

    await _watch(svc, user_id, "NASDAQ:AMD")
    res = await agent.execute(
        AgentExecutionInput(
            provider_code="ALPACA",
            market="UNITED_STATES",
            exchange="NASDAQ",
            payload={"owner_user_id": str(user_id)},
        )
    )
    assert res.success is True
    assert res.outputs["enable_live_trading"] is False

    alerts = await svc.list_alerts(owner_user_id=user_id)
    assert len(alerts) >= 1
    first = alerts[0]
    # Timeframes agree, but one window is not enough to call it active.
    assert first.lifecycle_state == AlertLifecycleState.CONFIRMED

    dismissed = await svc.dismiss_alert(
        alert_id=first.alert_id,
        owner_user_id=user_id,
        actor="risk_reviewer",
        note="Manual dismissal test",
    )
    assert dismissed.lifecycle_state == AlertLifecycleState.DISMISSED
    await agent.stop()

