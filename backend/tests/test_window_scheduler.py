"""Deterministic & live-Redis tests for M2.4.3 Real-Time Processing & Window Scheduler (34 scenarios)."""

import asyncio
from datetime import date, datetime, timedelta, timezone
import os
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from redis.asyncio import from_url as redis_from_url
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
from app.events_backbone import EventBackboneService, StandardEventEnvelope
from app.main import create_app
from app.market_data.scheduler import (
    BackpressureController,
    LateEventClassification,
    MarketCalendarResolver,
    MarketProcessingWindow,
    MarketWindowCheckpoint,
    MarketWindowRebuildHistory,
    PersonalProcessingWindow,
    PersonalWindowCheckpoint,
    SchedulerConfig,
    SchedulerJobRecord,
    SupervisedStreamWorker,
    WindowLifecycleManager,
    WindowSchedulerService,
    WindowState,
    WorkerState,
)

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")
T0 = datetime(2026, 12, 11, 14, 30, tzinfo=timezone.utc)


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


# --- 7-28: Timeframes, calendars, watermarks, lateness, rebuilds, backpressure ---


@pytest.mark.asyncio
async def test_timeframes_calendars_watermarks_and_backpressure() -> None:
    cal = MarketCalendarResolver()
    cal.indian_validator.register_verified_year(2026, {date(2026, 12, 25): "Christmas"}, exchange_code="NSE")

    # 7-12. All 6 timeframes (1m, 5m, 15m, 1h, 4h, 1d)
    for tf, exp_sec in [("1m", 60), ("5m", 300), ("15m", 900), ("1h", 3600), ("4h", 14400), ("1d", 86400)]:
        ws, we = cal.get_window_bounds(event_timestamp_utc=T0, timeframe=tf, market="UNITED_STATES")
        assert int((we - ws).total_seconds()) == exp_sec

    # 13-16. Indian Asia/Kolkata daily boundary & holiday vs US vs CRYPTO continuous
    ws_in, _ = cal.get_window_bounds(event_timestamp_utc=datetime(2026, 12, 11, 19, 0, tzinfo=timezone.utc), timeframe="1d", market="INDIA")
    # 19:00 UTC = 00:30 IST next day (Dec 12) -> start is Dec 11 18:30 UTC
    assert ws_in == datetime(2026, 12, 11, 18, 30, tzinfo=timezone.utc)
    ok_hol, _ = cal.is_session_tradable(market="INDIA", exchange="NSE", timestamp_utc=datetime(2026, 12, 25, 6, 0, tzinfo=timezone.utc))
    assert ok_hol is False
    ok_us, _ = cal.is_session_tradable(market="UNITED_STATES", exchange="NASDAQ", timestamp_utc=datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc))
    assert ok_us is True
    ok_cry, _ = cal.is_session_tradable(market="CRYPTO", exchange="BINANCE", timestamp_utc=datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc))
    assert ok_cry is True

    # 17-25. Event-time vs processing-time, missing event_time, future rejection, late tolerance, finalize, rebuild, too_late
    cfg = SchedulerConfig(allowed_lateness_seconds=60, rebuild_grace_seconds=300)
    mgr = WindowLifecycleManager(config=cfg, calendar=cal)

    # Missing event time refused (never substitutes processing time)
    r_miss = mgr.assign_event(
        event_id="e-miss",
        provider_code="ALPACA",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scope_key="AAPL",
        timeframe="1m",
        event_timestamp=None,
        ingestion_timestamp=T0,
        processing_timestamp=T0,
    )
    assert r_miss.rejected is True

    # Future event rejected
    r_fut = mgr.assign_event(
        event_id="e-fut",
        provider_code="ALPACA",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scope_key="AAPL",
        timeframe="1m",
        event_timestamp=T0 + timedelta(minutes=5),
        ingestion_timestamp=T0,
        processing_timestamp=T0,
    )
    assert r_fut.rejected is True and r_fut.lateness == LateEventClassification.FUTURE_REJECTED

    # On-time event opens window
    r_on = mgr.assign_event(
        event_id="e-on",
        provider_code="ALPACA",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scope_key="AAPL",
        timeframe="1m",
        event_timestamp=T0 + timedelta(seconds=20),
        ingestion_timestamp=T0 + timedelta(seconds=21),
        processing_timestamp=T0 + timedelta(seconds=21),
    )
    assert not r_on.rejected and r_on.lateness == LateEventClassification.ON_TIME
    wid = r_on.window.window_id

    # Late within tolerance while window OPEN
    r_late_ok = mgr.assign_event(
        event_id="e-late1",
        provider_code="ALPACA",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scope_key="AAPL",
        timeframe="1m",
        event_timestamp=T0 + timedelta(seconds=5),
        ingestion_timestamp=T0 + timedelta(seconds=25),
        processing_timestamp=T0 + timedelta(seconds=25),
    )
    assert r_late_ok.lateness == LateEventClassification.LATE_WITHIN_TOLERANCE
    assert r_late_ok.window.late_event_count == 1

    # Finalize after window_end + allowed_lateness_seconds -> duplicate finalization prevented
    fin_w, newly = mgr.try_finalize_window(window_id=wid, current_time_utc=T0 + timedelta(seconds=125))
    assert newly is True and fin_w.state == WindowState.FINALIZED
    _, newly_dup = mgr.try_finalize_window(window_id=wid, current_time_utc=T0 + timedelta(seconds=130))
    assert newly_dup is False and mgr.metrics.duplicate_finalizations_prevented == 1

    # Late event within rebuild_grace_seconds -> triggers REBUILDING & audit record
    r_reb = mgr.assign_event(
        event_id="e-reb",
        provider_code="ALPACA",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scope_key="AAPL",
        timeframe="1m",
        event_timestamp=T0 + timedelta(seconds=45),
        ingestion_timestamp=T0 + timedelta(seconds=180),
        processing_timestamp=T0 + timedelta(seconds=180),
    )
    assert r_reb.lateness == LateEventClassification.LATE_REQUIRES_REBUILD
    assert r_reb.requires_rebuild is True
    assert r_reb.window.state == WindowState.REBUILDING
    assert len(mgr.list_rebuilds()) == 1

    # Too late event (> allowed_lateness + rebuild_grace)
    r_tl = mgr.assign_event(
        event_id="e-toolate",
        provider_code="ALPACA",
        market="UNITED_STATES",
        exchange="NASDAQ",
        scope_key="AAPL",
        timeframe="1m",
        event_timestamp=T0 + timedelta(seconds=50),
        ingestion_timestamp=T0 + timedelta(seconds=600),
        processing_timestamp=T0 + timedelta(seconds=600),
    )
    assert r_tl.rejected is True and r_tl.lateness == LateEventClassification.TOO_LATE

    # 25. Idempotent scheduler job
    j1, is_new = mgr.register_job_idempotent(SchedulerJobRecord(job_id="j-1", window_id=wid))
    j2, is_new2 = mgr.register_job_idempotent(SchedulerJobRecord(job_id="j-1", window_id=wid))
    assert is_new is True and is_new2 is False and j1.job_id == j2.job_id

    # 27 & 28. Backpressure & bounded concurrency
    bp = BackpressureController(SchedulerConfig(max_in_flight=2, lag_degraded_threshold=10))
    assert bp.update_lag(15) is True and bp.is_degraded is True
    async with bp.acquire():
        assert bp.in_flight == 1
        assert bp.is_saturated is True


# --- 1-6: Live autonomous Redis supervised worker runtime verification ---


@pytest.mark.asyncio
async def test_live_supervised_worker_autonomous_runtime_and_shutdown() -> None:
    redis = redis_from_url(TEST_REDIS_URL, encoding="utf-8", decode_responses=True)
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    backbone = EventBackboneService(redis_client=redis, policy_service=policy)
    sched = WindowSchedulerService(policy_service=policy, redis_client=redis)

    stream = f"ifi:stream:test_sched_worker_{uuid4().hex[:8]}"
    group = "sched_grp"
    cfg = SchedulerConfig(poll_interval_seconds=0.05, pending_claim_idle_ms=100)

    worker = SupervisedStreamWorker(
        worker_id="w-live-1",
        stream_name=stream,
        group_name=group,
        backbone=backbone,
        on_event=lambda env: sched.process_incoming_event(
            envelope=env,
            timeframe="1m",
            processing_timestamp=env.occurred_at + timedelta(seconds=2),
            persist=False,
            publish_event=False,
        ),
        config=cfg,
        is_personal=False,
    )
    sched.register_worker(worker)

    # 4. Duplicate worker registration rejected
    with pytest.raises(ValueError, match="already registered"):
        sched.register_worker(worker)

    # 29. Personal/shared worker stream isolation enforced
    with pytest.raises(ValueError, match="Shared worker cannot consume a personal stream"):
        SupervisedStreamWorker(
            worker_id="w-bad",
            stream_name="ifi:personal:upstox.feed",
            group_name="g",
            backbone=backbone,
            on_event=lambda e: None,
            config=cfg,
            is_personal=False,
        )

    try:
        await backbone.consumer_manager.ensure_consumer_group(stream_name=stream, group_name=group)
        await sched.start_workers()
        await asyncio.sleep(0.08)
        assert worker.status.state in (WorkerState.RUNNING, WorkerState.DEGRADED)

        # Publish real event to Redis stream and let autonomous worker loop consume & XACK it
        env = StandardEventEnvelope(
            event_id=f"live-w-{uuid4().hex[:8]}",
            event_type="market_flow.trade_classified.v1",
            producer="ALPACA",
            provider_code="ALPACA",
            market="UNITED_STATES",
            occurred_at=T0,
            published_at=T0,
            payload={"instrument": "AAPL", "exchange": "NASDAQ"},
        )
        await backbone.publish(stream_name=stream, envelope=env)

        for _ in range(30):
            if worker.status.processed_count >= 1:
                break
            await asyncio.sleep(0.05)

        assert worker.status.processed_count >= 1
        assert len(sched.window_manager.list_windows()) == 1
        pend = await backbone.consumer_manager.inspect_pending(stream_name=stream, group_name=group)
        assert pend["pending_count"] == 0

        await sched.stop_workers()
        assert worker.status.state == WorkerState.STOPPED
    finally:
        await sched.stop_workers()
        await redis.delete(stream)
        await redis.aclose()


# --- 29-31: Personal isolation, DB persistence, entitlement rejection, & APIs ---


@pytest.mark.asyncio
async def test_scheduler_isolation_db_persistence_and_apis() -> None:
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        sched = WindowSchedulerService(
            policy_service=policy,
            session=session,
            redis_client=mock_redis,
        )

        # 30. Entitlement rejection
        with pytest.raises(DataAccessDeniedError):
            await sched.process_incoming_event(
                envelope=StandardEventEnvelope(
                    event_id="e-denied",
                    event_type="market_flow.trade_classified.v1",
                    producer="TWELVE_DATA",
                    provider_code="TWELVE_DATA",
                    market="UNITED_STATES",
                    occurred_at=T0,
                    published_at=T0,
                ),
                persist=False,
                publish_event=False,
            )

        # Personal Upstox window isolated to personal tables & personal stream
        up_res = await sched.process_incoming_event(
            envelope=StandardEventEnvelope(
                event_id="e-upx",
                event_type="personal.upstox.feed.received",
                producer="UPSTOX",
                provider_code="UPSTOX",
                market="INDIA",
                occurred_at=T0,
                published_at=T0,
                data_classification=DataClassification.PERSONAL_RESTRICTED,
                access_scope=DataAccessScope.PERSONAL,
                payload={"instrument": "NSE_EQ|RELIANCE", "exchange": "NSE"},
            ),
            processing_timestamp=T0 + timedelta(seconds=1),
            persist=True,
            publish_event=True,
        )
        assert not up_res.rejected

        # Shared ALPACA window persisted & published
        alp_res = await sched.process_incoming_event(
            envelope=StandardEventEnvelope(
                event_id="e-alp",
                event_type="market_flow.trade_classified.v1",
                producer="ALPACA",
                provider_code="ALPACA",
                market="UNITED_STATES",
                occurred_at=T0,
                published_at=T0,
                payload={"instrument": "AAPL", "exchange": "NASDAQ"},
            ),
            processing_timestamp=T0 + timedelta(seconds=1),
            persist=True,
            publish_event=True,
        )
        assert not alp_res.rejected

        for call in mock_redis.xadd.call_args_list:
            stream_name, fields = call.args[0], call.args[1]
            if "UPSTOX" in str(fields):
                assert stream_name.startswith("ifi:personal:")

        assert (await session.execute(select(func.count()).select_from(MarketProcessingWindow))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(PersonalProcessingWindow))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(MarketWindowCheckpoint))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(PersonalWindowCheckpoint))).scalar_one() >= 1

        await session.execute(delete(MarketWindowRebuildHistory))
        await session.execute(delete(MarketWindowCheckpoint))
        await session.execute(delete(PersonalWindowCheckpoint))
        await session.execute(delete(MarketProcessingWindow))
        await session.execute(delete(PersonalProcessingWindow))
        await session.commit()

    await engine.dispose()

    # 31. API endpoints & personal/shared isolation
    settings = Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6380/0",
        ENABLE_LIVE_TRADING=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.data_access_policy_service = policy
        app.state.scheduler_service = sched

        assert client.get("/api/v1/market-flow/scheduler/health").status_code == 200
        assert client.get("/api/v1/market-flow/scheduler/workers").status_code == 200
        assert client.get("/api/v1/market-flow/scheduler/lag").status_code == 200
        assert client.get("/api/v1/market-flow/scheduler/checkpoints").status_code == 200
        assert client.get("/api/v1/market-flow/scheduler/rebuilds").status_code == 200

        r_wins = client.get("/api/v1/market-flow/scheduler/windows")
        assert r_wins.status_code == 200 and r_wins.json()["total"] == 1
        assert client.get(f"/api/v1/market-flow/scheduler/windows/{alp_res.window.window_id}").status_code == 200

        # Personal Upstox window hidden under TEAM scope, visible under PERSONAL scope
        assert client.get(f"/api/v1/market-flow/scheduler/windows/{up_res.window.window_id}").status_code == 404
        assert client.get(f"/api/v1/market-flow/scheduler/windows/{up_res.window.window_id}?scope=PERSONAL").status_code == 200

    assert settings.ENABLE_LIVE_TRADING is False
