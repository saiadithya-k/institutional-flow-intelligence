"""Comprehensive tests for M2.4.5 Pipeline Monitoring & Diagnostics."""

from datetime import datetime, timedelta, timezone
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from redis.asyncio import from_url as redis_from_url
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.entitlements.enums import AuthorizationStatus, DataAccessScope, DataClassification
from app.entitlements.policy import DataAccessPolicyService
from app.entitlements.registry import ProviderEntitlementRegistry, seed_default_entitlements
from app.events_backbone.service import EventBackboneService
from app.main import create_app
from app.market_data.orchestration.schemas import PipelineExecutionContext
from app.market_data.orchestration.service import IntelligencePipelineService
from app.market_data.replay.schemas import ReplayEventRecord, ReplayJobCreateRequest, ReplayMode, ReplayRangeFilter
from app.market_data.replay.service import HistoricalReplayService
from app.market_data.scheduler.service import WindowSchedulerService
from app.monitoring import (
    AlertConditionType,
    ConsumerHealthSnapshot,
    DiagnosticFailureCategory,
    DiagnosticRecord,
    PipelineDiagnosticAlert,
    PipelineDiagnosticRecord,
    PipelineMonitoringService,
    ProviderHealthSnapshot,
    sanitize_error_text,
)

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")


def _approved_policy() -> DataAccessPolicyService:
    reg = seed_default_entitlements(ProviderEntitlementRegistry())
    for code in ("BINANCE", "UPSTOX"):
        rec = reg.get(code)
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


@pytest.mark.asyncio
async def test_monitoring_telemetry_diagnostics_alerts_and_apis() -> None:
    policy = _approved_policy()
    engine = create_async_engine(TEST_PG_URL, echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    redis = redis_from_url(TEST_REDIS_URL, decode_responses=True)
    now = datetime.now(timezone.utc)

    # 1. Secret sanitization
    assert "[REDACTED]" in sanitize_error_text("Auth failed token=secret_xyz123 api_key=abc999")
    assert "secret_xyz123" not in sanitize_error_text("Auth failed token=secret_xyz123")

    # 2. Orchestration, EventBackbone, Scheduler, Replay setup
    orch_svc = IntelligencePipelineService(policy_service=policy)
    t0 = now - timedelta(minutes=2)
    t1 = now - timedelta(minutes=1)
    shared_run = await orch_svc.run_pipeline(
        context=PipelineExecutionContext(
            pipeline_run_id=uuid4(),
            event_id="ev-mon-1",
            correlation_id="corr-mon-1",
            provider_code="BINANCE",
            market="CRYPTO",
            exchange="BINANCE",
            timeframe="1m",
            evaluation_cutoff=t1,
            event_timestamp=t0,
            window_start=t0,
            window_end=t1,
        ),
        persist=False,
        publish_event=False,
    )
    # Personal run must NEVER appear in unauthenticated monitoring routes
    personal_run = await orch_svc.run_pipeline(
        context=PipelineExecutionContext(
            pipeline_run_id=uuid4(),
            event_id="ev-mon-priv",
            correlation_id="corr-priv",
            provider_code="UPSTOX",
            market="INDIA",
            exchange="NSE",
            timeframe="1m",
            evaluation_cutoff=t1,
            event_timestamp=t0,
            window_start=t0,
            window_end=t1,
            access_scope=DataAccessScope.PERSONAL,
            data_classification=DataClassification.PERSONAL_RESTRICTED,
        ),
        persist=False,
        publish_event=False,
    )

    backbone = EventBackboneService(redis_client=redis, policy_service=policy)
    scheduler = WindowSchedulerService(policy_service=policy, orchestration_service=orch_svc)
    replay = HistoricalReplayService(policy_service=policy, orchestration_service=orch_svc)
    replay.register_historical_events(
        [
            ReplayEventRecord(
                event_id="rep-mon-1",
                source_timestamp=t0,
                provider_code="BINANCE",
                market="CRYPTO",
                exchange="BINANCE",
                instrument_id="BTCUSDT",
                timeframe="1m",
            )
        ]
    )
    r_job = await replay.create_job(
        ReplayJobCreateRequest(
            mode=ReplayMode.EVENT_REPLAY,
            filters=ReplayRangeFilter(
                provider_code="BINANCE",
                market="CRYPTO",
                timeframe="1m",
                start_timestamp=t0 - timedelta(minutes=1),
                end_timestamp=t1 + timedelta(minutes=1),
            ),
        )
    )
    await replay.execute_job(r_job.replay_id)

    async with session_factory() as session:
        mon = PipelineMonitoringService(
            orchestration_service=orch_svc,
            event_backbone_service=backbone,
            scheduler_service=scheduler,
            replay_service=replay,
            session=session,
            stale_data_threshold_seconds=60.0,
            consumer_inactivity_threshold_seconds=30.0,
        )

        # Register inactive consumer, missed scheduler job (with 0 running workers), stale provider
        mon.register_consumer_heartbeat(
            ConsumerHealthSnapshot(
                consumer_name="worker-1",
                group_name="flow_grp",
                stream_name="ifi:stream:market.raw",
                is_active=True,
                pending_messages=150,
                last_activity_at=now - timedelta(seconds=300),
            )
        )
        mon.register_scheduler_job_status(
            job_id="window_close_1m",
            enabled=True,
            missed=True,
            failed=True,
            consecutive_failures=3,
        )
        mon.record_provider_telemetry(
            ProviderHealthSnapshot(
                provider_code="BINANCE",
                available=True,
                last_successful_fetch=now - timedelta(seconds=600),
            )
        )
        # Personal UPSTOX telemetry ignored
        mon.record_provider_telemetry(
            ProviderHealthSnapshot(provider_code="UPSTOX", available=True)
        )

        # Record diagnostic with secret redaction
        diag = await mon.record_diagnostic(
            DiagnosticRecord(
                component="scheduler",
                failure_category=DiagnosticFailureCategory.WORKER_UNAVAILABLE,
                correlation_id="corr-mon-1",
                related_id="window_close_1m",
                instrument_id=42,
                error_description="Worker auth failed token=supersecret123",
            )
        )
        assert "supersecret123" not in diag.error_description

        # Evaluate alerts twice -> deduplicated (occurrence_count == 2)
        await mon.evaluate_alerts()
        alerts = await mon.evaluate_alerts()
        by_cond = {a.condition_type: a for a in alerts}
        assert AlertConditionType.INACTIVE_CONSUMER in by_cond
        assert AlertConditionType.PENDING_BACKLOG in by_cond
        assert AlertConditionType.SCHEDULER_WORKER_UNAVAILABLE in by_cond
        assert AlertConditionType.REPEATED_JOB_FAILURE in by_cond
        assert AlertConditionType.STALE_MARKET_DATA in by_cond
        assert by_cond[AlertConditionType.SCHEDULER_WORKER_UNAVAILABLE].occurrence_count == 2

        # Verify Postgres persistence
        d_cnt = await session.scalar(
            select(func.count()).select_from(PipelineDiagnosticRecord).where(
                PipelineDiagnosticRecord.diagnostic_id == diag.diagnostic_id
            )
        )
        a_cnt = await session.scalar(
            select(func.count()).select_from(PipelineDiagnosticAlert).where(
                PipelineDiagnosticAlert.dedup_key == by_cond[AlertConditionType.SCHEDULER_WORKER_UNAVAILABLE].dedup_key
            )
        )
        assert d_cnt == 1 and a_cnt == 1

        # Service healthy vs processing degraded
        health = mon.health_summary(database_healthy=True, redis_healthy=True)
        assert health.service_status == "healthy"
        assert health.processing_status == "degraded"

        # Cleanup DB rows
        await session.execute(delete(PipelineDiagnosticRecord).where(PipelineDiagnosticRecord.diagnostic_id == diag.diagnostic_id))
        for al in alerts:
            await session.execute(delete(PipelineDiagnosticAlert).where(PipelineDiagnosticAlert.dedup_key == al.dedup_key))
        await session.commit()

        # API endpoints verification (all 10 endpoints)
        app = create_app(
            Settings(
                DATABASE_URL=TEST_PG_URL,
                REDIS_URL=TEST_REDIS_URL,
                ENABLE_LIVE_TRADING=False,
            )
        )
        with TestClient(app) as client:
            app.state.monitoring_service = mon
            assert client.get("/api/v1/monitoring/health").status_code == 200
            pipes = client.get("/api/v1/monitoring/pipelines").json()
            assert pipes["total"] >= 1
            exec_ids = {p["execution_id"] for p in pipes["items"]}
            assert str(shared_run.pipeline_run_id) in exec_ids
            assert str(personal_run.pipeline_run_id) not in exec_ids
            assert client.get(f"/api/v1/monitoring/pipelines/{shared_run.pipeline_run_id}").status_code == 200
            assert client.get(f"/api/v1/monitoring/pipelines/{personal_run.pipeline_run_id}").status_code == 404
            assert client.get("/api/v1/monitoring/events").status_code == 200
            assert client.get("/api/v1/monitoring/consumers").json()["total"] == 1
            sched_json = client.get("/api/v1/monitoring/scheduler").json()
            assert sched_json["worker_unavailable_warning"] is True
            assert client.get("/api/v1/monitoring/replay").json()["total_jobs"] == 1
            provs = client.get("/api/v1/monitoring/providers").json()
            assert all(p["provider_code"] != "UPSTOX" for p in provs["items"])
            diags_json = client.get("/api/v1/monitoring/diagnostics?component=scheduler").json()
            assert diags_json["total_diagnostics"] == 1
            assert diags_json["total_alerts"] >= 5
            assert client.get("/api/v1/monitoring/metrics").status_code == 200

    await redis.aclose()
    await engine.dispose()


@pytest.mark.asyncio
async def test_running_stream_worker_emits_poll_heartbeat_preventing_false_inactivity_warning():
    """Verify idle-polling SupervisedStreamWorker refreshes consumer heartbeat cleanly."""
    from app.events_backbone.service import EventBackboneService
    from app.market_data.scheduler import SchedulerConfig, SupervisedStreamWorker, WindowSchedulerService
    from app.market_data.scheduler.schemas import WorkerStatusRecord
    from app.monitoring.schemas import ConsumerHealthSnapshot
    from app.monitoring.service import PipelineMonitoringService

    policy = _approved_policy()
    redis = redis_from_url(TEST_REDIS_URL, decode_responses=True)
    backbone = EventBackboneService(redis_client=redis, policy_service=policy)
    scheduler = WindowSchedulerService(policy_service=policy)
    mon = PipelineMonitoringService(
        event_backbone_service=backbone,
        scheduler_service=scheduler,
        consumer_inactivity_threshold_seconds=30.0,
    )

    async def _noop(_env):
        return {}

    def _on_hb(status: WorkerStatusRecord) -> None:
        mon.register_consumer_heartbeat(
            ConsumerHealthSnapshot(
                consumer_name=status.worker_id,
                group_name=status.group_name,
                stream_name=status.stream_name,
                is_active=True,
                last_activity_at=status.last_heartbeat_at or datetime.now(timezone.utc),
            )
        )

    worker = SupervisedStreamWorker(
        worker_id="ifi-market-raw-worker",
        stream_name="ifi:stream:market.raw",
        group_name="ifi-workers",
        backbone=backbone,
        on_event=_noop,
        on_heartbeat=_on_hb,
        config=SchedulerConfig(poll_interval_seconds=0.1),
    )
    # Seed an initially stale timestamp and confirm a healthy poll clears it
    stale_ts = datetime.now(timezone.utc) - timedelta(seconds=300)
    mon.register_consumer_heartbeat(
        ConsumerHealthSnapshot(
            consumer_name="ifi-market-raw-worker",
            group_name="ifi-workers",
            stream_name="ifi:stream:market.raw",
            is_active=True,
            last_activity_at=stale_ts,
        )
    )
    assert mon.health_summary().warnings == ["inactive_consumers:1"]

    processed = await worker.run_once()
    assert processed == 0
    health = mon.health_summary()
    assert health.warnings == []
    assert health.processing_status == "healthy"
    await redis.aclose()
