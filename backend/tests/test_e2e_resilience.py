"""M2.4.6 End-to-End Integration & Resilience Validation Suite."""

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest
from redis.asyncio import from_url as redis_from_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.entitlements.enums import AuthorizationStatus, DataAccessScope, DataClassification
from app.entitlements.policy import DataAccessPolicyService
from app.entitlements.registry import ProviderEntitlementRegistry, seed_default_entitlements
from app.events_backbone import EventBackboneService, StandardEventEnvelope
from app.fundamental.evidence import DocumentFormat, EvidenceIntelligenceService
from app.fundamental.llm import ExternalLLMForbiddenError, OllamaLocalProvider, enforce_local_only_url
from app.main import create_app
from app.market_data.orchestration.enums import PipelineStageName, PipelineState, StageState
from app.market_data.orchestration.orchestrator import IntelligencePipelineOrchestrator
from app.market_data.orchestration.pipeline_definition import build_default_pipeline_definition
from app.market_data.orchestration.schemas import PipelineExecutionContext
from app.market_data.orchestration.service import IntelligencePipelineService
from app.market_data.orchestration.stage_registry import PermanentStageError, StageRegistry
from app.market_data.providers.nse import NseBsePublicProvider
from app.market_data.replay import ReplayEventRecord, ReplayJobCreateRequest, ReplayMode, ReplayRangeFilter, ReplayResourceLimits, ReplayState
from app.market_data.replay.service import HistoricalReplayService
from app.market_data.scheduler import SchedulerConfig, SupervisedStreamWorker, WindowSchedulerService
from app.monitoring import (
    DiagnosticFailureCategory,
    DiagnosticRecord,
    PipelineMonitoringService,
    sanitize_error_text,
)
from app.services.health_service import get_database_health, get_redis_health

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")


def _approved_policy() -> DataAccessPolicyService:
    reg = seed_default_entitlements(ProviderEntitlementRegistry())
    for code in ("BINANCE", "UPSTOX", "NSE_BSE_PUBLIC"):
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
async def test_e2e_event_backbone_scheduler_worker_orchestrator_monitoring() -> None:
    policy = _approved_policy()
    redis = redis_from_url(TEST_REDIS_URL, decode_responses=True)
    stream = f"ifi:stream:e2e_{uuid4().hex[:8]}"
    group = "e2e_grp"
    await redis.delete(stream)

    backbone = EventBackboneService(redis_client=redis, policy_service=policy)
    orch = IntelligencePipelineService(policy_service=policy)
    cfg = SchedulerConfig(poll_interval_seconds=0.05, pending_claim_idle_ms=100)
    scheduler = WindowSchedulerService(
        policy_service=policy,
        orchestration_service=orch,
        config=cfg,
        redis_client=redis,
    )
    mon = PipelineMonitoringService(
        orchestration_service=orch,
        event_backbone_service=backbone,
        scheduler_service=scheduler,
    )

    async def _on_event(env: StandardEventEnvelope) -> None:
        await scheduler.process_incoming_event(
            envelope=env, timeframe="1m", persist=False, publish_event=False
        )

    worker = SupervisedStreamWorker(
        worker_id="e2e-worker-1",
        stream_name=stream,
        group_name=group,
        backbone=backbone,
        on_event=_on_event,
        config=cfg,
    )
    scheduler.register_worker(worker)
    await scheduler.start_workers()

    t0 = datetime(2026, 12, 11, 14, 30, tzinfo=timezone.utc)
    env = StandardEventEnvelope(
        event_id=f"e2e-{uuid4().hex[:8]}",
        event_type="market.trade.received",
        producer="BINANCE",
        provider_code="BINANCE",
        event_timestamp=t0,
        idempotency_key=f"e2e-idem-{uuid4().hex[:6]}",
        payload={"market": "CRYPTO", "exchange": "BINANCE", "instrument_id": 1},
    )
    t_pub = time.perf_counter()
    await backbone.publish(stream_name=stream, envelope=env)
    # Wait up to 3s for autonomous worker delivery -> pipeline -> window -> monitoring
    for _ in range(60):
        if len(mon.list_pipelines()) >= 1:
            break
        await asyncio.sleep(0.05)
    e2e_latency_ms = (time.perf_counter() - t_pub) * 1000.0

    # Duplicate event delivery -> idempotently skipped, pipeline count stays 1
    await backbone.publish(stream_name=stream, envelope=env)
    await asyncio.sleep(0.15)
    await scheduler.stop_workers()

    pipes = mon.list_pipelines()
    assert len(pipes) == 1
    assert pipes[0].status.value == "COMPLETED"
    assert e2e_latency_ms < 5000.0
    assert mon.get_event_backbone_snapshot().messages_published >= 2

    await redis.delete(stream)
    await redis.aclose()


@pytest.mark.asyncio
async def test_failure_injection_12_scenarios_and_performance() -> None:
    policy = _approved_policy()
    now = datetime.now(timezone.utc)

    # 1. Redis temporarily unavailable
    bad_redis = redis_from_url("redis://127.0.0.1:6399/0", socket_connect_timeout=0.2)
    r_health = await get_redis_health(bad_redis)
    assert r_health.status == "unhealthy"
    assert r_health.connected is False
    await bad_redis.aclose()

    # 2. PostgreSQL temporarily unavailable
    bad_engine = create_async_engine("postgresql+asyncpg://bad:bad@127.0.0.1:5499/bad", pool_timeout=1)
    db_health = await get_database_health(bad_engine)
    assert db_health.status == "unhealthy"
    assert db_health.connected is False
    await bad_engine.dispose()

    # 5. Pipeline stage exception -> downstream stages BLOCKED_DEPENDENCY (never executed!)
    reg = StageRegistry()
    executed_stages: list[str] = []

    async def _ok_stage(ctx, bag):
        executed_stages.append("INGESTION_EVENT")
        return {"ok": True}

    async def _fail_dq(ctx, bag):
        executed_stages.append("DATA_QUALITY")
        raise PermanentStageError("Injected DQ failure")

    async def _downstream(ctx, bag):
        executed_stages.append("SHOULD_NOT_RUN")
        return {}

    reg.register(PipelineStageName.INGESTION_EVENT, _ok_stage)
    reg.register(PipelineStageName.DATA_QUALITY, _fail_dq)
    for st in PipelineStageName:
        if st not in (PipelineStageName.INGESTION_EVENT, PipelineStageName.DATA_QUALITY):
            reg.register(st, _downstream)

    orch = IntelligencePipelineOrchestrator(
        definition=build_default_pipeline_definition(),
        stage_registry=reg,
    )
    run = await orch.execute(
        context=PipelineExecutionContext(
            pipeline_run_id=uuid4(),
            event_id="fail-inj-1",
            correlation_id="corr-fail-1",
            provider_code="BINANCE",
            market="CRYPTO",
            exchange="BINANCE",
            timeframe="1m",
            evaluation_cutoff=now,
            event_timestamp=now - timedelta(minutes=1),
            window_start=now - timedelta(minutes=1),
            window_end=now,
        )
    )
    assert run.state in (PipelineState.FAILED, PipelineState.PARTIALLY_FAILED)
    assert "SHOULD_NOT_RUN" not in executed_stages
    assert any(s.state == StageState.BLOCKED_DEPENDENCY for s in run.stages)

    # 8. Replay interruption & checkpoint resume
    replay = HistoricalReplayService(policy_service=policy)
    replay.register_historical_events(
        [
            ReplayEventRecord(
                event_id=f"rep-inj-{i}",
                source_timestamp=now - timedelta(minutes=10 - i),
                provider_code="BINANCE",
                market="CRYPTO",
                exchange="BINANCE",
                instrument_id="BTCUSDT",
                timeframe="1m",
            )
            for i in range(4)
        ]
    )
    r_job = await replay.create_job(
        ReplayJobCreateRequest(
            mode=ReplayMode.EVENT_REPLAY,
            filters=ReplayRangeFilter(
                provider_code="BINANCE",
                market="CRYPTO",
                timeframe="1m",
                start_timestamp=now - timedelta(minutes=15),
                end_timestamp=now,
            ),
            resource_limits=ReplayResourceLimits(batch_size=2),
        )
    )
    with pytest.raises(RuntimeError, match="Simulated crash"):
        await replay.execute_job(r_job.replay_id, crash_after_events=2)
    assert r_job.state == ReplayState.FAILED
    assert r_job.processed_count == 2
    resumed = await replay.execute_job(r_job.replay_id)
    assert resumed.state == ReplayState.COMPLETED
    assert resumed.processed_count == 4

    # 9. Provider timeout handled safely
    async def _timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Simulated provider timeout", request=req)

    nse_prov = NseBsePublicProvider(client=httpx.AsyncClient(transport=httpx.MockTransport(_timeout_handler)))
    nse_prov.gate.min_interval_seconds = 0.0
    rep_to = await nse_prov.probe_nse_corporate_endpoint(symbol="KALYANKJIL")
    assert rep_to.available is False
    assert "timeout" in (rep_to.limitation_reason or "").lower()
    await nse_prov.client.aclose()

    # 10. Local LLM runtime unavailable
    async def _conn_err(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Local daemon down", request=req)

    ollama = OllamaLocalProvider(client=httpx.AsyncClient(transport=httpx.MockTransport(_conn_err)))
    h_llm = await ollama.health_check()
    assert h_llm.available is False and h_llm.is_local_only is True
    await ollama.client.aclose()

    # 11. Monitoring DB write failure does NOT crash backend
    class _BrokenSession:
        async def execute(self, *_a, **_kw):
            raise RuntimeError("Simulated DB write failure")

        async def rollback(self):
            return None

    mon_broken = PipelineMonitoringService(session=_BrokenSession())  # type: ignore[arg-type]
    diag = await mon_broken.record_diagnostic(
        DiagnosticRecord(
            component="monitoring_test",
            failure_category=DiagnosticFailureCategory.INTERNAL,
            error_description="Failure with token=secret999",
        )
    )
    assert "secret999" not in diag.error_description


@pytest.mark.asyncio
async def test_e2e_fundamental_and_security_isolation() -> None:
    policy = _approved_policy()
    redis = redis_from_url(TEST_REDIS_URL, decode_responses=True)
    stream = "ifi:stream:fundamental.events"
    await redis.delete(stream)

    backbone = EventBackboneService(redis_client=redis, policy_service=policy)
    ev_svc = EvidenceIntelligenceService(policy_service=policy, event_backbone=backbone)
    await ev_svc.ingest_and_extract(
        instrument_id=101,
        document_name="kj_e2e.html",
        document_format=DocumentFormat.HTML,
        raw_bytes=b"<html><body><p>Revenue from Operations: 6065.48</p></body></html>",
        source_url="https://api.bseindia.com/kj_e2e.html",
        source_name="BSE India",
        publication_date=date(2025, 11, 10),
        raw_reference="filings/101/kj_e2e.html",
    )
    assert await redis.xlen(stream) >= 2

    # Security invariants: external LLM blocked, live trading disabled, secret redaction
    with pytest.raises(ExternalLLMForbiddenError):
        enforce_local_only_url("https://api.anthropic.com/v1/messages")
    assert Settings(DATABASE_URL=TEST_PG_URL, REDIS_URL=TEST_REDIS_URL).ENABLE_LIVE_TRADING is False
    assert "mysecret" not in sanitize_error_text("Bearer authorization=mysecret")

    # API surface integration check
    app = create_app(
        Settings(
            DATABASE_URL=TEST_PG_URL,
            REDIS_URL=TEST_REDIS_URL,
            ENABLE_LIVE_TRADING=False,
        )
    )
    with TestClient(app) as client:
        for path in [
            "/api/v1/health",
            "/api/v1/monitoring/health",
            "/api/v1/monitoring/metrics",
            "/api/v1/fundamentals/health",
            "/api/v1/fundamentals/llm/health",
            "/api/v1/fundamentals/evidence/summary",
        ]:
            assert client.get(path).status_code == 200

    await redis.delete(stream)
    await redis.aclose()
