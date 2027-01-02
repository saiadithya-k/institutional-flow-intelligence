"""Surveillance uses real evidence: live key format, distinct windows, honest lifecycle, saved results."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.entitlements.enums import DataClassification
from app.main import create_app
from app.market_data.institutional.enums import DetectorStatus
from app.security.dependencies import get_current_user
from app.security.enums import UserStatus
from app.security.permissions import permissions_for_roles
from app.security.schemas import AuthenticatedPrincipal
from app.surveillance.enums import AlertLifecycleState as S
from app.surveillance.enums import PolicyCategory
from app.surveillance.evidence import find_patterns
from app.surveillance.instrument_keys import key_matches
from app.surveillance.models import SurveillanceAlert, SurveillanceStockState
from app.surveillance.schemas import AlertPolicyUpdateRequest, SurveillancePreferenceUpdateRequest
from tests.test_institutional_surveillance import (
    TEST_PG_URL,
    TEST_REDIS_URL,
    _build_isolated_service,
    _seed_instrument_signal,
    _watch,
)

NOW = datetime.now(timezone.utc)


@pytest.mark.parametrize(
    ("watch", "provider", "exchange", "market", "expected"),
    [
        ("BINANCE:BTCUSDT", "BTCUSDT", "BINANCE", "CRYPTO", True),
        ("NASDAQ:AAPL", "AAPL", "NASDAQ", "UNITED_STATES", True),
        ("NYSE:JPM", "JPM", "NASDAQ", "UNITED_STATES", True),
        ("NASDAQ:AAPL", "AAPL", None, "UNITED_STATES", True),
        ("NASDAQ:AAPL", "MSFT", "NASDAQ", "UNITED_STATES", False),
        ("NSE:TCS", "TCS", "BSE", "INDIA", False),
        ("NSE:TCS", "TCS", None, "CRYPTO", False),
    ],
)
def test_watchlist_keys_match_pipeline_keys(watch, provider, exchange, market, expected) -> None:
    assert key_matches(watch, provider, exchange=exchange, market=market) is expected


async def test_live_trade_keys_reach_the_watchlist() -> None:
    """Live feeds use "AAPL"; the watchlist stores "NASDAQ:AAPL"."""
    svc, user = _build_isolated_service(), uuid4()
    _seed_instrument_signal(svc, instrument_key="AAPL")
    await _watch(svc, user, "NASDAQ:AAPL")
    res = await svc.run_cycle(owner_user_id=user, publish_events=False)
    state = svc.universe.get_state(str(user), "NASDAQ:AAPL")
    assert state.buying_score == 82.0
    assert res["alerts_changed"][0].instrument_key == "NASDAQ:AAPL"


async def test_checking_the_same_window_again_is_not_persistence() -> None:
    svc, user = _build_isolated_service(), uuid4()
    await _watch(svc, user, "NASDAQ:AAPL")

    def seed(minutes_ago: float) -> None:
        _seed_instrument_signal(
            svc, instrument_key="NASDAQ:AAPL", consecutive_aligned=0, watermark=NOW - timedelta(minutes=minutes_ago)
        )

    async def cycle():
        svc.universe.forget_evaluations(str(user))  # Force a full check each time.
        await svc.run_cycle(owner_user_id=user, publish_events=False)
        return svc.universe.get_state(str(user), "NASDAQ:AAPL")

    seed(10)
    for _ in range(5):
        state = await cycle()
    assert state.persistence_windows == 1
    alerts = await svc.list_alerts(owner_user_id=user)
    assert {a.lifecycle_state for a in alerts} == {S.CONFIRMED}  # Strong, but seen in one window only.

    seed(5)  # A newer window with the same activity.
    state = await cycle()
    assert state.persistence_windows == 2
    lead = next(
        a for a in await svc.list_alerts(owner_user_id=user) if a.category == PolicyCategory.UNUSUAL_BUYING_ACTIVITY
    )
    assert lead.lifecycle_state == S.ACTIVE
    history = await svc.get_alert_history(alert_id=lead.alert_id, owner_user_id=user)
    assert [h.new_state for h in history] == [S.DETECTED, S.VALIDATING, S.CONFIRMED, S.ACTIVE]
    assert history[-1].recorded_at > history[0].recorded_at  # ACTIVE came later, not in the same moment.
    assert "2 data windows" in history[-1].reason


async def test_one_weak_detector_stays_in_validating() -> None:
    svc, user = _build_isolated_service(), uuid4()
    await _watch(svc, user, "NASDAQ:AMD")
    _seed_instrument_signal(svc, instrument_key="NASDAQ:AMD", consecutive_aligned=0)
    for c in svc.validator.institutional_service.engine._candidates.values():
        c.evidence_records = c.evidence_records[:1]
    svc.validator.confirmation_service.engine._latest.clear()
    scores = svc.validator.flow_strength_service.engine._latest_scores
    for key in [k for k in scores if k[2] != "5m"]:
        del scores[key]
    await svc.run_cycle(owner_user_id=user, publish_events=False)
    alerts = await svc.list_alerts(owner_user_id=user)
    assert alerts and all(a.lifecycle_state == S.VALIDATING for a in alerts)


async def test_without_a_baseline_nothing_is_confirmed() -> None:
    """A few random trades after a cold start can score high. That must not look like a finding."""
    svc, user = _build_isolated_service(), uuid4()
    await _watch(svc, user, "NASDAQ:AAPL", "NASDAQ:COLD")
    for key in ("NASDAQ:AAPL", "NASDAQ:COLD"):
        _seed_instrument_signal(svc, instrument_key=key)
    for s in svc.validator.flow_strength_service.engine.list_latest_scores():
        s.missing_evidence.extend(["volume_surge", "volume_percentile"])
    for c in svc.validator.institutional_service.engine._candidates.values():
        if c.provider_instrument_key == "NASDAQ:COLD":  # One detector only; the other had too little data.
            c.evidence_records[1].status = DetectorStatus.INSUFFICIENT_DATA
    await svc.run_cycle(owner_user_id=user, publish_events=False)
    states = {a.instrument_key: a.lifecycle_state for a in await svc.list_alerts(owner_user_id=user)
              if a.category == PolicyCategory.UNUSUAL_BUYING_ACTIVITY}
    assert states == {"NASDAQ:AAPL": S.VALIDATING}
    cold = svc.universe.get_state(str(user), "NASDAQ:COLD")
    assert [d.detector_name for d in cold.detector_contributions] == ["volume_anomaly"]
    assert "too little history" in cold.evidence.missing[0]


async def test_old_data_never_alerts_and_closes_open_alerts() -> None:
    svc, user = _build_isolated_service(), uuid4()
    await _watch(svc, user, "NASDAQ:AAPL", "NASDAQ:MSFT")
    old = NOW - timedelta(hours=5)
    _seed_instrument_signal(svc, instrument_key="NASDAQ:MSFT", watermark=old)
    _seed_instrument_signal(svc, instrument_key="NASDAQ:AAPL")
    await svc.run_cycle(owner_user_id=user, publish_events=False)
    alerts = await svc.list_alerts(owner_user_id=user)
    assert {a.instrument_key for a in alerts} == {"NASDAQ:AAPL"}
    msft = svc.universe.get_state(str(user), "NASDAQ:MSFT")
    assert msft.evidence.freshness == "STALE"
    assert any("not as current activity" in m for m in msft.evidence.missing)

    svc.validator.institutional_service.engine._candidates.clear()
    _seed_instrument_signal(svc, instrument_key="NASDAQ:AAPL", watermark=old)
    await svc.run_cycle(owner_user_id=user, publish_events=False)
    alerts = await svc.list_alerts(owner_user_id=user)
    assert all(a.lifecycle_state == S.RESOLVED for a in alerts)
    assert "No new data" in alerts[0].resolution_reason


async def test_a_sharp_drop_is_reported_not_closed_at_once() -> None:
    svc, user = _build_isolated_service(), uuid4()
    await _watch(svc, user, "NASDAQ:AAPL")
    _seed_instrument_signal(svc, instrument_key="NASDAQ:AAPL", buying_strength=85.0)
    await svc.run_cycle(owner_user_id=user, publish_events=False)
    _seed_instrument_signal(svc, instrument_key="NASDAQ:AAPL", buying_strength=30.0, selling_strength=20.0)
    await svc.run_cycle(owner_user_id=user, publish_events=False)
    drop = next(
        a
        for a in await svc.list_alerts(owner_user_id=user)
        if a.category == PolicyCategory.SUDDEN_ACTIVITY_DETERIORATION
    )
    assert drop.lifecycle_state == S.ACTIVE


async def test_evidence_separates_fact_from_inference_and_incidents_group_alerts() -> None:
    svc, user = _build_isolated_service(), uuid4()
    await _watch(svc, user, "NASDAQ:AAPL")
    _seed_instrument_signal(svc, instrument_key="NASDAQ:AAPL")
    await svc.run_cycle(owner_user_id=user, publish_events=False)
    alerts = await svc.list_alerts(owner_user_id=user)
    assert len(alerts) > 1
    assert PolicyCategory.WATCHLIST_STOCK_ACTIVITY not in {a.category for a in alerts}  # Only noise here.

    incidents = await svc.list_incidents(owner_user_id=user)
    assert len(incidents) == 1 and len(incidents[0].alert_ids) == len(alerts)
    ev = incidents[0].evidence
    assert ev.freshness == "FRESH" and ev.source_reliability == "HIGH"
    assert {p.pattern for p in ev.patterns} >= {"ABNORMAL_VOLUME", "LARGE_TRADES"}
    assert any("trades with price" in m for m in ev.measured)
    assert "Whether large investors are involved" in ev.inferred
    assert "does not identify who traded" in ev.notice
    assert any("unusual volume measured 3.60 against a normal level of 1.00" in w for w in ev.why)


def test_evidence_on_both_sides_has_no_direction() -> None:
    svc = _build_isolated_service()
    for direction, confidence in (("BUY", 80.0), ("SELL", 78.0)):
        _seed_instrument_signal(svc, instrument_key="NASDAQ:AAPL", direction=direction, confidence=confidence)
    patterns = find_patterns(svc.validator.institutional_service.engine.list_candidates())
    assert {p.direction.value for p in patterns} == {"NEUTRAL"}
    assert len(patterns) == len({p.pattern for p in patterns}) == 2
    assert patterns[0].label.endswith("on both sides")

    svc = _build_isolated_service()
    for direction, confidence in (("BUY", 90.0), ("SELL", 40.0)):  # One side is clearly stronger.
        _seed_instrument_signal(svc, instrument_key="NASDAQ:AAPL", direction=direction, confidence=confidence)
    patterns = find_patterns(svc.validator.institutional_service.engine.list_candidates())
    assert {p.direction.value for p in patterns} == {"BUY"}


async def test_scheduled_checks_are_saved_and_survive_a_restart() -> None:
    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    user = uuid4()
    try:
        first = _build_isolated_service()
        async with factory() as s:
            wl = (await first.list_watchlists(owner_user_id=user, session=s))[0]
            from app.surveillance.schemas import WatchlistItemCreateRequest

            for symbol in ("AAPL", "MUTED"):
                await first.add_watchlist_item(
                    watchlist_id=wl.id,
                    owner_user_id=user,
                    req=WatchlistItemCreateRequest(symbol=symbol, exchange="NASDAQ", market="UNITED_STATES"),
                    session=s,
                )
            await first.update_preferences(
                owner_user_id=user, req=SurveillancePreferenceUpdateRequest(muted_symbols=["MUTED"]), session=s
            )
            rule = next(
                p
                for p in first.list_policies(owner_user_id=user)
                if p.category == PolicyCategory.MULTI_TIMEFRAME_CONFIRMATION
            )
            for _ in range(2):  # Changing the same rule twice must update it, not add a second one.
                await first.update_policy(
                    policy_id=rule.id, owner_user_id=user, req=AlertPolicyUpdateRequest(enabled=False), session=s
                )
            assert sum(1 for p in first.list_policies(owner_user_id=user) if p.owner_user_id == user) == 1
            await s.commit()

        # A new process: nobody has opened the page, and only the database knows this user.
        restarted = _build_isolated_service()
        restarted.session_factory = factory
        for symbol in ("AAPL", "MUTED"):
            _seed_instrument_signal(restarted, instrument_key=symbol)
        await restarted.run_scheduled_surveillance_pass()

        async with factory() as s:
            rows = list(await s.scalars(select(SurveillanceAlert).where(SurveillanceAlert.owner_user_id == user)))
            assert {r.symbol for r in rows} == {"AAPL"}  # The mute was respected.
            assert PolicyCategory.MULTI_TIMEFRAME_CONFIRMATION.value not in {r.category for r in rows}
            assert rows[0].evidence_detail["why"]
            states = await s.scalar(
                select(func.count()).select_from(SurveillanceStockState).where(SurveillanceStockState.owner_user_id == user)
            )
            assert states == 2
    finally:
        await engine.dispose()


def test_a_viewer_cannot_read_the_owners_personal_data() -> None:
    app = create_app(Settings(DATABASE_URL=TEST_PG_URL, REDIS_URL=TEST_REDIS_URL, APP_ENV="testing"))

    async def viewer() -> AuthenticatedPrincipal:
        return AuthenticatedPrincipal(
            user_id=uuid4(), email="v@example.com", username="viewer", status=UserStatus.ACTIVE,
            is_super_admin=False, roles=["VIEWER"], permissions=permissions_for_roles(["VIEWER"]),
        )

    with TestClient(app) as client:
        owner = app.dependency_overrides[get_current_user]
        _seed_instrument_signal(
            app.state.surveillance_service, provider_code="UPSTOX", instrument_key="NSE:SECRET",
            market="INDIA", data_classification=DataClassification.PERSONAL_RESTRICTED,
        )
        url = "/api/v1/market-flow/strength"
        assert "SECRET" in client.get(url, params={"scope": "PERSONAL"}).text
        app.dependency_overrides[get_current_user] = viewer
        for path in ("strength", "signals", "leaderboards"):
            res = client.get(f"/api/v1/market-flow/{path}", params={"scope": "PERSONAL"})
            assert res.status_code == 403 and "SECRET" not in res.text
        assert client.post("/api/v1/surveillance/cycle", params={"scope": "PERSONAL"}).status_code == 403
        assert client.post("/api/v1/upstox/connect").json()["error"]["code"] == "OWNER_ONLY"
        assert "SECRET" not in client.get(url).text
        app.dependency_overrides[get_current_user] = owner


def test_an_administrator_can_ask_for_only_their_own_watchlist_and_alerts() -> None:
    app = create_app(Settings(DATABASE_URL=TEST_PG_URL, REDIS_URL=TEST_REDIS_URL, APP_ENV="testing"))
    with TestClient(app) as client:
        me = uuid4()
        other = uuid4()

        async def admin() -> AuthenticatedPrincipal:
            return AuthenticatedPrincipal(
                user_id=me, email="a@example.com", username="admin", status=UserStatus.ACTIVE,
                is_super_admin=True, roles=["SUPER_ADMIN"], permissions=permissions_for_roles(["SUPER_ADMIN"]),
            )

        app.dependency_overrides[get_current_user] = admin
        lists = app.state.surveillance_service.watchlists
        lists.ensure_default_watchlist(owner_user_id=other)
        url = "/api/v1/surveillance/watchlists"
        assert str(other) in {w["owner_user_id"] for w in client.get(url).json()["items"]}
        own = client.get(url, params={"mine": True}).json()["items"]
        assert {w["owner_user_id"] for w in own if w["access_scope"] == "PERSONAL"} == {str(me)}
        assert client.get("/api/v1/alerts/stats", params={"mine": True}).json()["total"] == 0
        assert client.get("/api/v1/alerts", params={"mine": True}).json()["total"] == 0
        assert client.get("/api/v1/surveillance/status", params={"mine": True}).status_code == 200
