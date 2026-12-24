"""Comprehensive tests for M2.4.4 Historical Replay & Recovery Engine (36 scenarios)."""

from datetime import datetime, timedelta, timezone
import os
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
from app.main import create_app
from app.market_data.orchestration.enums import PipelineStageName
from app.market_data.replay import (
    CalculationVersionManifest,
    CalculationVersionRegistry,
    ComparisonOutcome,
    HistoricalReplayService,
    MarketReplayCheckpoint,
    MarketReplayJob,
    PersonalReplayCheckpoint,
    PersonalReplayJob,
    PromotionStatus,
    ReplayEventRecord,
    ReplayJobCreateRequest,
    ReplayMode,
    ReplayRangeFilter,
    ReplayResourceLimits,
    ReplayState,
    VersionReproducibilityMode,
    sort_historical_events,
)
from app.market_data.scheduler.backpressure import BackpressureController
from app.market_data.scheduler.schemas import SchedulerConfig

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")
T0 = datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc)


def _approved_policy(codes: list[str]) -> tuple[DataAccessPolicyService, ProviderEntitlementRegistry]:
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
    return DataAccessPolicyService(reg), reg


def _make_events(
    *,
    count: int = 4,
    provider_code: str = "BINANCE",
    market: str = "CRYPTO",
    exchange: str = "BINANCE",
    instrument_id: str = "BTCUSDT",
    sector: str = "DIGITAL_ASSETS",
    scope: DataAccessScope = DataAccessScope.TEAM,
    classification: DataClassification = DataClassification.PUBLIC,
    with_versions: bool = True,
) -> list[ReplayEventRecord]:
    out: list[ReplayEventRecord] = []
    for i in range(count):
        out.append(
            ReplayEventRecord(
                event_id=f"{provider_code.lower()}-ev-{i}",
                source_timestamp=T0 + timedelta(minutes=i),
                exchange_timestamp=T0 + timedelta(minutes=i),
                provider_sequence=i + 1,
                provider_code=provider_code,
                market=market,
                exchange=exchange,
                instrument_id=instrument_id,
                sector=sector,
                timeframe="1m",
                payload={"metrics": {"flow_strength_score": 72.5 + i, "buying_strength": 70.0}},
                original_versions=CalculationVersionManifest() if with_versions else None,
                access_scope=scope,
                data_classification=classification,
            )
        )
    return out


# --- Scenarios 1-12: Replay modes, deterministic ordering, duplicates, missing fields ---


@pytest.mark.asyncio
async def test_replay_modes_and_deterministic_ordering() -> None:
    policy, _ = _approved_policy(["BINANCE"])
    svc = HistoricalReplayService(policy_service=policy)
    events = _make_events(count=3)
    # Add out-of-order, duplicate, missing-sequence, and missing-timestamp events
    events_unordered = [
        events[2],
        events[0],
        events[0],  # duplicate
        ReplayEventRecord(
            event_id="binance-noseq",
            source_timestamp=T0 + timedelta(minutes=1, seconds=30),
            provider_sequence=None,
            provider_code="BINANCE",
            market="CRYPTO",
            exchange="BINANCE",
            instrument_id="BTCUSDT",
            sector="DIGITAL_ASSETS",
            timeframe="1m",
            original_versions=CalculationVersionManifest(),
        ),
        ReplayEventRecord(
            event_id="binance-nots",
            source_timestamp=None,
            provider_code="BINANCE",
            market="CRYPTO",
            exchange="BINANCE",
            instrument_id="BTCUSDT",
            sector="DIGITAL_ASSETS",
            timeframe="1m",
        ),
        events[1],
    ]
    svc.register_historical_events(events_unordered)

    # Direct ordering verification (scenarios 8-12)
    batch = sort_historical_events(events_unordered)
    assert [e.event_id for e in batch.ordered_events] == [
        "binance-ev-0",
        "binance-ev-1",
        "binance-noseq",
        "binance-ev-2",
    ]
    assert batch.duplicate_event_ids == ["binance-ev-0"]
    assert batch.rejected_missing_timestamp_ids == ["binance-nots"]
    assert "binance-ev-0" in batch.out_of_order_event_ids
    assert batch.sequence_ambiguity_event_ids == ["binance-noseq"]

    # Cross-market ordering rejected
    with pytest.raises(ValueError, match="Cross-market"):
        sort_historical_events([events[0], events[1].model_copy(update={"market": "UNITED_STATES"})])

    base_filter = ReplayRangeFilter(
        provider_code="BINANCE",
        market="CRYPTO",
        exchange="BINANCE",
        instrument_id="BTCUSDT",
        sector="DIGITAL_ASSETS",
        timeframe="1m",
        start_timestamp=T0 - timedelta(minutes=1),
        end_timestamp=T0 + timedelta(minutes=10),
    )

    # 1-7: All 7 replay modes
    for mode, extra in [
        (ReplayMode.EVENT_REPLAY, {}),
        (ReplayMode.WINDOW_REBUILD, {}),
        (ReplayMode.INSTRUMENT_REPLAY, {}),
        (ReplayMode.MARKET_REPLAY, {}),
        (ReplayMode.SECTOR_REPLAY, {}),
        (ReplayMode.PIPELINE_RECOVERY, {}),
        (ReplayMode.DEPENDENCY_REBUILD, {"trigger_stage": PipelineStageName.ORDER_FLOW_ANALYTICS}),
    ]:
        job = await svc.create_job(
            ReplayJobCreateRequest(mode=mode, filters=base_filter, **extra)
        )
        done = await svc.execute_job(job.replay_id)
        assert done.state == ReplayState.COMPLETED_WITH_ERRORS  # due to binance-nots
        assert done.processed_count == 4
        assert done.duplicate_skipped_count == 1
        assert done.sequence_ambiguity_count == 1
        if mode == ReplayMode.DEPENDENCY_REBUILD:
            assert "TRADE_CLASSIFICATION" not in done.affected_stages
            assert "FLOW_STRENGTH_SCORING" in done.affected_stages
            assert "SIGNAL_GENERATION" in done.affected_stages


# --- Scenarios 13-23: Checkpointing, crash-and-resume, pause/cancel/restart, AS_WAS vs LATEST ---


@pytest.mark.asyncio
async def test_crash_recovery_checkpoint_resume_and_reproducibility() -> None:
    policy, _ = _approved_policy(["BINANCE"])
    svc = HistoricalReplayService(policy_service=policy)
    svc.register_historical_events(_make_events(count=5, with_versions=True))

    flt = ReplayRangeFilter(
        provider_code="BINANCE",
        market="CRYPTO",
        timeframe="1m",
        start_timestamp=T0 - timedelta(minutes=1),
        end_timestamp=T0 + timedelta(minutes=10),
    )

    # 13-15. Crash during processing after batch 1 (2 events)
    job = await svc.create_job(
        ReplayJobCreateRequest(
            mode=ReplayMode.EVENT_REPLAY,
            reproducibility_mode=VersionReproducibilityMode.AS_WAS,
            filters=flt,
            resource_limits=ReplayResourceLimits(batch_size=2),
        )
    )
    with pytest.raises(RuntimeError, match="Simulated crash during replay processing"):
        await svc.execute_job(job.replay_id, crash_after_events=2)
    assert job.state == ReplayState.FAILED
    assert job.processed_count == 2  # batch 1 committed, batch 2 not started
    assert len(svc.list_checkpoints(job.replay_id)) == 1

    # Resume from last committed checkpoint without reprocessing batch 1
    resumed = await svc.execute_job(job.replay_id)
    assert resumed.state == ReplayState.COMPLETED
    assert resumed.processed_count == 5

    # 16. Crash during checkpoint persistence
    job_chk_fail = await svc.create_job(
        ReplayJobCreateRequest(
            mode=ReplayMode.EVENT_REPLAY,
            filters=flt,
            resource_limits=ReplayResourceLimits(batch_size=2),
        )
    )

    async def _fail_chk(_chk):
        raise RuntimeError("Simulated checkpoint persistence crash")

    with pytest.raises(RuntimeError, match="Simulated checkpoint persistence crash"):
        await svc.execute_job(job_chk_fail.replay_id, checkpoint_hook=_fail_chk)
    assert job_chk_fail.state == ReplayState.FAILED
    assert len(svc.list_checkpoints(job_chk_fail.replay_id)) == 0
    # Recover cleanly on resume
    recovered = await svc.execute_job(job_chk_fail.replay_id)
    assert recovered.state == ReplayState.COMPLETED
    assert recovered.processed_count == 5

    # 17-19. Restart, Pause, Cancel
    restarted = await svc.restart_job(job.replay_id)
    assert restarted.state == ReplayState.COMPLETED
    assert restarted.processed_count == 5

    paused = await svc.pause_job(job.replay_id)
    assert paused.state == ReplayState.PAUSED
    cancelled = await svc.cancel_job(job.replay_id)
    assert cancelled.state == ReplayState.CANCELLED
    with pytest.raises(ValueError, match="Cancelled"):
        await svc.execute_job(job.replay_id)

    # 20-23. AS_WAS unavailable version -> NON_REPRODUCIBLE (never silent fallback)
    bad_ver = CalculationVersionManifest(scoring_version="0.9.9-legacy")
    non_repro = await svc.create_job(
        ReplayJobCreateRequest(
            mode=ReplayMode.EVENT_REPLAY,
            reproducibility_mode=VersionReproducibilityMode.AS_WAS,
            filters=flt,
            requested_versions=bad_ver,
        )
    )
    assert non_repro.state == ReplayState.NON_REPRODUCIBLE
    with pytest.raises(ValueError, match="unavailable"):
        await svc.execute_job(non_repro.replay_id)


# --- Scenarios 24-31: Comparison, throttling, live priority, personal isolation, revocation ---


@pytest.mark.asyncio
async def test_comparison_throttling_and_personal_isolation() -> None:
    policy, reg = _approved_policy(["BINANCE", "UPSTOX"])
    live_bp = BackpressureController(SchedulerConfig(max_in_flight=1, lag_degraded_threshold=10))
    live_bp.update_lag(15)  # saturate live backpressure
    svc = HistoricalReplayService(policy_service=policy, live_backpressure=live_bp)

    svc.register_historical_events(_make_events(count=2, provider_code="BINANCE"))
    svc.register_historical_events(
        _make_events(
            count=2,
            provider_code="UPSTOX",
            market="INDIA",
            exchange="NSE",
            instrument_id="RELIANCE",
            scope=DataAccessScope.PERSONAL,
            classification=DataClassification.PERSONAL_RESTRICTED,
        )
    )

    # 24, 28, 29: Comparison + throttling + live priority yield
    b_job = await svc.create_job(
        ReplayJobCreateRequest(
            mode=ReplayMode.EVENT_REPLAY,
            filters=ReplayRangeFilter(
                provider_code="BINANCE",
                market="CRYPTO",
                timeframe="1m",
                start_timestamp=T0 - timedelta(minutes=1),
                end_timestamp=T0 + timedelta(minutes=10),
            ),
            resource_limits=ReplayResourceLimits(batch_size=1, throttle_delay_ms=1),
        )
    )
    await svc.execute_job(b_job.replay_id)
    assert svc.resource_controller.live_priority_yields >= 1
    assert svc.resource_controller.throttle_sleeps >= 1

    cmp_rep = svc.compare_job_outputs(
        replay_id=b_job.replay_id,
        original_outputs={"flow_strength_score": 73.50001, "buying_strength": 70.0, "extra_old": 1},
        tolerance=1e-3,
    )
    assert cmp_rep.exact_matches == 1
    assert cmp_rep.numerically_equivalent == 1
    assert cmp_rep.missing_outputs == 1

    # 30, 32: Personal Upstox replay isolation + unauthorized promotion blocked
    u_job = await svc.create_job(
        ReplayJobCreateRequest(
            mode=ReplayMode.INSTRUMENT_REPLAY,
            filters=ReplayRangeFilter(
                provider_code="UPSTOX",
                market="INDIA",
                exchange="NSE",
                instrument_id="RELIANCE",
                timeframe="1m",
                start_timestamp=T0 - timedelta(minutes=1),
                end_timestamp=T0 + timedelta(minutes=10),
            ),
            access_scope=DataAccessScope.PERSONAL,
            data_classification=DataClassification.PERSONAL_RESTRICTED,
        )
    )
    await svc.execute_job(u_job.replay_id)
    assert svc.get_job(u_job.replay_id, scope=DataAccessScope.TEAM) is None
    assert svc.get_job(u_job.replay_id, scope=DataAccessScope.PERSONAL) is not None

    with pytest.raises(DataAccessDeniedError):
        svc.promote_results(replay_id=u_job.replay_id, actor="user", target_scope=DataAccessScope.TEAM)
    assert u_job.promotion_status == PromotionStatus.DENIED

    # 31. Entitlement revocation during replay blocks resume
    u_paused = await svc.create_job(
        ReplayJobCreateRequest(
            mode=ReplayMode.INSTRUMENT_REPLAY,
            filters=ReplayRangeFilter(
                provider_code="UPSTOX",
                market="INDIA",
                exchange="NSE",
                instrument_id="RELIANCE",
                timeframe="1m",
                start_timestamp=T0 - timedelta(minutes=1),
                end_timestamp=T0 + timedelta(minutes=10),
            ),
            access_scope=DataAccessScope.PERSONAL,
            data_classification=DataClassification.PERSONAL_RESTRICTED,
        )
    )
    await svc.pause_job(u_paused.replay_id)
    up_rec = reg.get("UPSTOX")
    assert up_rec is not None
    reg.register(
        up_rec.model_copy(update={"authorization_status": AuthorizationStatus.REVOKED}),
        actor="admin",
        replace=True,
    )
    with pytest.raises(DataAccessDeniedError):
        await svc.execute_job(u_paused.replay_id)


# --- Scenarios 27, 33, 34: Real Postgres + Redis persistence, isolation, & APIs ---


@pytest.mark.asyncio
async def test_replay_real_postgres_redis_isolation_and_apis() -> None:
    policy, _ = _approved_policy(["BINANCE", "UPSTOX"])
    engine = create_async_engine(TEST_PG_URL, echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    redis = redis_from_url(TEST_REDIS_URL, decode_responses=True)

    shared_stream = "ifi:replay.binance"
    personal_stream = "ifi:personal:replay.upstox"
    await redis.delete(shared_stream, personal_stream)

    async with session_factory() as session:
        svc = HistoricalReplayService(policy_service=policy, session=session, redis_client=redis)
        svc.register_historical_events(_make_events(count=2, provider_code="BINANCE"))
        svc.register_historical_events(
            _make_events(
                count=2,
                provider_code="UPSTOX",
                market="INDIA",
                exchange="NSE",
                instrument_id="RELIANCE",
                scope=DataAccessScope.PERSONAL,
                classification=DataClassification.PERSONAL_RESTRICTED,
            )
        )

        b_job = await svc.create_job(
            ReplayJobCreateRequest(
                mode=ReplayMode.EVENT_REPLAY,
                filters=ReplayRangeFilter(
                    provider_code="BINANCE",
                    market="CRYPTO",
                    timeframe="1m",
                    start_timestamp=T0 - timedelta(minutes=1),
                    end_timestamp=T0 + timedelta(minutes=10),
                ),
            )
        )
        await svc.execute_job(b_job.replay_id)

        u_job = await svc.create_job(
            ReplayJobCreateRequest(
                mode=ReplayMode.INSTRUMENT_REPLAY,
                filters=ReplayRangeFilter(
                    provider_code="UPSTOX",
                    market="INDIA",
                    exchange="NSE",
                    instrument_id="RELIANCE",
                    timeframe="1m",
                    start_timestamp=T0 - timedelta(minutes=1),
                    end_timestamp=T0 + timedelta(minutes=10),
                ),
                access_scope=DataAccessScope.PERSONAL,
                data_classification=DataClassification.PERSONAL_RESTRICTED,
            )
        )
        await svc.execute_job(u_job.replay_id)

        # Verify personal vs shared Postgres tables
        m_cnt = await session.scalar(
            select(func.count()).select_from(MarketReplayJob).where(MarketReplayJob.replay_id == b_job.replay_id)
        )
        m_leak = await session.scalar(
            select(func.count()).select_from(MarketReplayJob).where(MarketReplayJob.replay_id == u_job.replay_id)
        )
        p_cnt = await session.scalar(
            select(func.count()).select_from(PersonalReplayJob).where(PersonalReplayJob.replay_id == u_job.replay_id)
        )
        assert m_cnt == 1 and m_leak == 0 and p_cnt == 1

        # Verify Redis stream isolation
        assert await redis.xlen(shared_stream) >= 1
        assert await redis.xlen(personal_stream) >= 1

        # Cleanup DB rows
        await session.execute(delete(MarketReplayJob).where(MarketReplayJob.replay_id == b_job.replay_id))
        await session.execute(delete(MarketReplayCheckpoint).where(MarketReplayCheckpoint.replay_id == b_job.replay_id))
        await session.execute(delete(PersonalReplayJob).where(PersonalReplayJob.replay_id == u_job.replay_id))
        await session.execute(delete(PersonalReplayCheckpoint).where(PersonalReplayCheckpoint.replay_id == u_job.replay_id))
        await session.commit()

        # API endpoints verification (33)
        svc.session = None  # Avoid cross-loop asyncpg calls from TestClient's BlockingPortal
        app = create_app(Settings(ENABLE_LIVE_TRADING=False))
        with TestClient(app) as client:
            app.state.replay_service = svc
            assert client.get("/api/v1/market-flow/replay/health").status_code == 200
            r_jobs = client.get("/api/v1/market-flow/replay/jobs?scope=TEAM").json()
            assert all(item["data_classification"] != "PERSONAL_RESTRICTED" for item in r_jobs["items"])
            assert client.get(f"/api/v1/market-flow/replay/jobs/{u_job.replay_id}?scope=TEAM").status_code == 404
            assert client.get(f"/api/v1/market-flow/replay/jobs/{u_job.replay_id}?scope=PERSONAL").status_code == 200
            assert client.get(f"/api/v1/market-flow/replay/jobs/{b_job.replay_id}/checkpoints").status_code == 200
            cov = client.get("/api/v1/market-flow/replay/coverage?provider_code=BINANCE&timeframe=1m").json()
            assert cov["available_events"] == 2
            bad_post = client.post(
                "/api/v1/market-flow/replay/jobs",
                json={
                    "mode": "EVENT_REPLAY",
                    "filters": {
                        "provider_code": "UPSTOX",
                        "timeframe": "1m",
                        "start_timestamp": T0.isoformat(),
                        "end_timestamp": (T0 + timedelta(minutes=5)).isoformat(),
                    },
                },
            )
            assert bad_post.status_code == 403

    await redis.delete(shared_stream, personal_stream)
    await redis.aclose()
    await engine.dispose()
