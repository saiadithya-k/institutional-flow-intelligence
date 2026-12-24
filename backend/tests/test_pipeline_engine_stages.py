"""End-to-end tests for the real pipeline: from a trade to a saved signal.

All trades here are synthetic. They use TEST- instrument names, carry the `is_synthetic_test` flag,
and the database tests run only against a database whose name ends in `_test`.
"""

from datetime import datetime, timedelta, timezone
import os
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entitlements.enums import DataAccessScope, DataClassification
from app.events_backbone.processor import PermanentDeliveryError
from app.events_backbone.schemas import StandardEventEnvelope
from app.market_data.aggregation.models import MarketSectorClassification
from app.market_data.flow.enums import AggregateStatus
from app.market_data.flow.models import MarketFlowAggregate, TradeFlowObservation
from app.market_data.flow_scoring.models import MarketFlowStrengthScore
from app.market_data.leaderboards.models import (
    MarketFlowLeaderboardEntry,
    MarketFlowLeaderboardSnapshot,
)
from app.market_data.orchestration.engine_stages import SYNTHETIC_FLAG, PipelineEngines
from app.market_data.orchestration.enums import PipelineStageName, PipelineState, StageState
from app.market_data.orchestration.models import (
    MarketPipelineRun,
    MarketPipelineStageRun,
    PipelineStateSnapshot,
)
from app.market_data.orchestration.schemas import PipelineExecutionContext
from app.market_data.orchestration.service import IntelligencePipelineService
from app.market_data.orchestration.state_store import restore_engines, save_state
from app.market_data.replay.enums import ReplayState
from app.market_data.scheduler.service import WindowSchedulerService
from app.market_data.signals.enums import SignalLifecycleStatus
from app.market_data.signals.models import MarketFlowSignal
from app.monitoring.service import PipelineMonitoringService
from tests.conftest import make_test_policy_service

DB_URL = os.environ.get("IFI_TEST_DATABASE_URL", "")
needs_test_db = pytest.mark.skipif(
    not DB_URL or not (make_url(DB_URL).database or "").endswith("_test"),
    reason="Set IFI_TEST_DATABASE_URL to a separate database whose name ends in _test.",
)
# Midnight today keeps restored trades inside the restore period and one trading day.
START = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
MINUTES = 26


def _payload(key: str, minute: int, n: int, *, start: datetime = START, **extra: object) -> dict:
    """Quiet balanced trading for 20 minutes, then heavy buying."""
    ts = start + timedelta(minutes=minute, seconds=n * 5)
    burst = minute >= 20
    seller = n % 2 == 1 and not (burst and n != 1)
    return {
        SYNTHETIC_FLAG: True,
        "exchange": "BINANCE",
        "instrument": key,
        "trade_price": str(100 + (minute - 19) * 0.2 * burst),
        "trade_quantity": str(1 + (n % 3) * 0.5 + 15 * burst),
        "exchange_trade_id": f"TEST-{key}-{minute}-{n}",
        "is_buyer_maker": seller,
        "currency": "USDT",
        "source_timestamp": ts.isoformat(),
        "received_timestamp": (ts + timedelta(milliseconds=50)).isoformat(),
        **extra,
    }


def _ctx(payload: dict, **extra: object) -> PipelineExecutionContext:
    ts = datetime.fromisoformat(payload["source_timestamp"])
    end = ts.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return PipelineExecutionContext(
        **{
            "event_id": str(payload.get("exchange_trade_id")),
            "market": "CRYPTO",
            "exchange": "BINANCE",
            "provider_code": "BINANCE",
            "provider_instrument_key": payload.get("instrument"),
            "evaluation_cutoff": end,
            "event_timestamp": ts,
            **extra,
        }
    )


def _service(session_factory=None, *, allow_synthetic: bool = True) -> IntelligencePipelineService:
    policy = make_test_policy_service(["BINANCE", "ALPACA"])
    return IntelligencePipelineService(
        policy_service=policy,
        engines=PipelineEngines.create(policy, allow_synthetic=allow_synthetic),
        session_factory=session_factory,
    )


async def _feed(svc: IntelligencePipelineService, keys: list[str], *, persist: bool = False) -> list:
    runs = []
    for minute in range(MINUTES):
        for n in range(8):
            for key in keys:
                p = _payload(key, minute, n)
                runs.append(
                    await svc.run_pipeline(
                        context=_ctx(p), initial_payload=p, persist=persist, publish_event=False
                    )
                )
    return runs


def _stages(run) -> dict:
    return {s.stage_name: s for s in run.stages}


async def test_trades_become_a_buying_signal() -> None:
    svc = _service()
    runs = await _feed(svc, ["TEST-A"])
    failures = [s.failure_reason for r in runs for s in r.stages if s.failure_reason]
    assert failures == []

    # A trade inside an open window stops after the window update.
    first = _stages(runs[0])
    assert first[PipelineStageName.ORDER_FLOW_ANALYTICS].state == StageState.COMPLETED
    assert first[PipelineStageName.INSTITUTIONAL_DETECTION].state == StageState.SKIPPED_NOT_APPLICABLE
    # The first trade of the next minute closes the window and runs all ten stages.
    assert runs[8].state == PipelineState.COMPLETED

    e = svc.engines
    [score] = [s for s in e.flow_strength.engine.get_instrument_scores("TEST-A") if s.timeframe == "1m"]
    assert score.window_start == START + timedelta(minutes=MINUTES - 2)
    assert score.score_status.value == "READY"
    assert score.buying_strength > score.selling_strength and score.net_directional_bias > 0
    assert e.institutional.engine.list_candidates()
    signals = e.signals.engine.lifecycle.list_active()
    assert any(s.direction.value == "BUY" for s in signals), [s.category for s in signals]
    # No signal existed during the quiet, balanced period.
    assert all(s.first_detected_at > START + timedelta(minutes=20) for s in signals if s.direction.value == "BUY")


async def test_window_totals_match_the_trades() -> None:
    svc = _service()
    await _feed(svc, ["TEST-A"])
    [window] = [
        a
        for a in svc.engines.order_flow.aggregator.list_aggregates(instrument_key="TEST-A", timeframe="5m")
        if a.window_start == START + timedelta(minutes=5)
    ]
    # Per minute, quantities are 1, 1.5, 2, 1, 1.5, 2, 1, 1.5 and odd trades are sells.
    assert window.status == AggregateStatus.FINAL
    assert window.total_trade_count == 40
    assert float(window.buy_quantity) == 5 * (1 + 2 + 1.5 + 1)
    assert float(window.sell_quantity) == 5 * (1.5 + 1 + 2 + 1.5)


async def test_running_totals_equal_a_full_recount() -> None:
    svc = _service()
    await _feed(svc, ["TEST-A"])
    agg = svc.engines.order_flow.aggregator
    for w in agg.list_aggregates():
        key = (w.provider_code, w.provider_instrument_key, w.timeframe, w.window_start)
        recount = agg._build_aggregate(
            w_key=key,
            w_end=w.window_end,
            market=w.market,
            trades=agg.trades_in(w),
            cvd_vol=w.cvd_volume,
            cvd_val=w.cvd_value,
            status=w.status,
        )
        assert w == recount


async def test_repeated_and_late_trades_are_not_counted_twice() -> None:
    svc = _service()
    a, b = _payload("TEST-A", 0, 0), _payload("TEST-A", 0, 3)
    for p in (a, b):
        await svc.run_pipeline(context=_ctx(p), initial_payload=p)
    again = await svc.run_pipeline(context=_ctx(a, event_id="other-event"), initial_payload=a)
    late_p = _payload("TEST-A", 0, 1)
    late = await svc.run_pipeline(context=_ctx(late_p), initial_payload=late_p)
    for run, word in ((again, "DUPLICATE"), (late, "OUT_OF_ORDER")):
        stage = _stages(run)[PipelineStageName.TRADE_CLASSIFICATION]
        assert stage.state == StageState.SKIPPED_NOT_APPLICABLE and word in stage.skip_reason
    [w] = svc.engines.order_flow.aggregator.list_aggregates(timeframe="1m")
    assert w.total_trade_count == 2


async def test_bad_test_and_personal_trades_are_kept_out() -> None:
    p = _payload("TEST-A", 0, 0)
    refused = await _service(allow_synthetic=False).run_pipeline(context=_ctx(p), initial_payload=p)
    assert refused.state == PipelineState.FAILED and "Test trades" in refused.failure_reason

    svc = _service()
    bad = {**p, "trade_quantity": "-1"}
    assert (await svc.run_pipeline(context=_ctx(bad), initial_payload=bad)).state == PipelineState.PARTIALLY_FAILED

    p2 = _payload("TEST-A", 0, 2)
    personal = await svc.run_pipeline(
        context=_ctx(
            p2,
            provider_code="ALPACA",
            access_scope=DataAccessScope.PERSONAL,
            data_classification=DataClassification.PERSONAL_RESTRICTED,
        ),
        initial_payload=p2,
    )
    assert _stages(personal)[PipelineStageName.TRADE_CLASSIFICATION].state == StageState.SKIPPED_NOT_APPLICABLE
    assert svc.engines.order_flow.aggregator.list_aggregates() == []


async def test_scheduler_passes_the_trade_and_reports_failures() -> None:
    svc = _service()
    sched = WindowSchedulerService(policy_service=svc.policy_service, orchestration_service=svc)

    def envelope(payload: dict) -> StandardEventEnvelope:
        return StandardEventEnvelope(
            event_id=str(uuid4()),
            event_type="market.trade",
            producer="BINANCE",
            provider_code="BINANCE",
            market="CRYPTO",
            occurred_at=datetime.fromisoformat(payload["source_timestamp"]),
            idempotency_key=str(uuid4()),
            payload=payload,
        )

    good, bad = _payload("TEST-A", 0, 0), {**_payload("TEST-A", 0, 1), "trade_price": "0"}
    await sched.process_incoming_event(envelope=envelope(good), persist=False, publish_event=False)
    assert len(svc.engines.order_flow.aggregator.list_aggregates(timeframe="1m")) == 1
    with pytest.raises(PermanentDeliveryError):
        await sched.process_incoming_event(
            envelope=envelope(bad), persist=False, publish_event=False, raise_on_failure=True
        )
    assert "FAILED" in {j.status.value for j in sched.window_manager._jobs.values()}


@pytest.fixture
async def db():
    engine = create_async_engine(DB_URL)
    tables = (
        "trade_flow_observations, market_flow_aggregates, market_flow_cvd_state, "
        "institutional_activity_candidates, institutional_activity_evidence, institutional_activity_history, "
        "market_flow_strength_scores, market_flow_strength_score_history, market_flow_confirmations, "
        "market_flow_confirmation_history, market_sector_classifications, market_sector_aggregations, "
        "market_market_aggregations, market_aggregation_history, market_flow_leaderboard_snapshots, "
        "market_flow_leaderboard_entries, market_flow_leaderboard_history, market_flow_signals, "
        "market_flow_signal_history, market_flow_alert_delivery_log, market_pipeline_runs, "
        "market_pipeline_stage_runs, pipeline_state_snapshots, pipeline_state_history"
    )
    # Safe: `needs_test_db` only allows a database whose name ends in _test.
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables}"))
    yield async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables}"))
    await engine.dispose()


@needs_test_db
async def test_results_are_saved_and_survive_a_restart(db) -> None:
    keys = ["TEST-A", "TEST-B"]
    async with db() as s:
        s.add_all(
            MarketSectorClassification(
                provider_instrument_key=k,
                market="CRYPTO",
                sector_id="TEST-SECTOR",
                sector_name="Test sector",
                classification_source="synthetic test",
                effective_from=START - timedelta(days=1),
            )
            for k in keys
        )
        await s.commit()
    live = _service(db)
    await restore_engines(db, live.engines)
    runs = await _feed(live, keys, persist=True)
    assert [s.failure_reason for r in runs for s in r.stages if s.failure_reason] == []

    async with db() as s:
        count = lambda m: s.scalar(select(func.count()).select_from(m))  # noqa: E731
        assert await count(TradeFlowObservation) == len(runs)
        for model in (
            MarketFlowAggregate,
            MarketFlowStrengthScore,
            MarketFlowSignal,
            MarketPipelineRun,
            PipelineStateSnapshot,
        ):
            assert await count(model) > 0, model.__tablename__
        # Both instruments share a cutoff: no entry may point to a missing snapshot or repeat.
        orphans = await s.scalar(
            select(func.count())
            .select_from(MarketFlowLeaderboardEntry)
            .where(MarketFlowLeaderboardEntry.snapshot_id.not_in(select(MarketFlowLeaderboardSnapshot.id)))
        )
        assert orphans == 0
        repeated = (
            await s.execute(
                select(MarketFlowLeaderboardEntry.snapshot_id)
                .group_by(MarketFlowLeaderboardEntry.snapshot_id, MarketFlowLeaderboardEntry.entity_id)
                .having(func.count() > 1)
            )
        ).all()
        assert repeated == []

    restarted = _service(db)
    counts = await restore_engines(db, restarted.engines)
    assert counts["trade"] == len(runs) and counts["signal"] > 0
    old, new = live.engines, restarted.engines

    def by_key(items, key):
        return {key(i): i.model_dump(mode="json") for i in items}

    for read, key in (
        (lambda e: e.flow_strength.engine.list_latest_scores(), lambda i: (i.provider_instrument_key, i.timeframe)),
        (lambda e: e.confirmation.engine.list_latest(), lambda i: i.provider_instrument_key),
        (lambda e: e.institutional.engine.list_candidates(), lambda i: i.candidate_key),
        (lambda e: e.aggregation.engine.list_sectors(), lambda i: (i.sector_id, i.timeframe)),
        (lambda e: e.aggregation.engine.list_markets(), lambda i: i.timeframe),
        (lambda e: e.leaderboard.engine.list_snapshots(), lambda i: i.leaderboard_id),
        (lambda e: e.signals.engine.lifecycle.list_all(), lambda i: i.signal_id),
    ):
        assert by_key(read(old), key) and by_key(read(new), key) == by_key(read(old), key)

    def windows(e):
        return {
            (a.provider_instrument_key, a.timeframe, a.window_start): (
                a.status,
                a.total_trade_count,
                a.volume_delta,
                a.cvd_volume,
                a.close_price,
            )
            for a in e.order_flow.aggregator.list_aggregates()
        }

    assert windows(new) == windows(old)

    # The next trade gives the same score with or without the restart, and a resent one is ignored.
    p = _payload("TEST-A", MINUTES, 0)
    results = []
    for svc in (live, restarted):
        run = await svc.run_pipeline(context=_ctx(p), initial_payload=p, persist=False)
        assert run.state == PipelineState.COMPLETED
        [sc] = [s for s in svc.engines.flow_strength.engine.get_instrument_scores("TEST-A") if s.timeframe == "1m"]
        results.append((sc.buying_strength, sc.selling_strength, sc.evidence_confidence, sc.net_bias_change))
    assert results[0] == results[1]
    resent = _payload("TEST-B", MINUTES - 1, 7)
    run = await restarted.run_pipeline(context=_ctx(resent), initial_payload=resent, persist=True)
    assert _stages(run)[PipelineStageName.ORDER_FLOW_ANALYTICS].skip_reason == "Trade was already counted."


@needs_test_db
async def test_personal_results_are_refused_by_shared_state(db) -> None:
    svc = _service()
    await _feed(svc, ["TEST-A"])
    score = svc.engines.flow_strength.engine.list_latest_scores()[0]
    async with db() as s:
        with pytest.raises(ValueError, match="personal"):
            await save_state(
                s, [score.model_copy(update={"data_classification": DataClassification.PERSONAL_RESTRICTED})]
            )


@needs_test_db
async def test_acknowledging_a_signal_survives_a_restart(db, monkeypatch) -> None:
    from app.core.config import Settings
    from app.main import create_app

    svc = _service(db)
    await _feed(svc, ["TEST-A"], persist=True)
    signal = svc.engines.signals.engine.lifecycle.list_active()[0]
    settings = Settings(
        APP_ENV="testing",
        DATABASE_URL=DB_URL,
        REDIS_URL=os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/15"),
    )
    with TestClient(create_app(settings)) as client:
        lifecycle = client.app.state.signal_service.engine.lifecycle
        assert lifecycle.get(signal.signal_id) is not None
        # The route refuses unapproved providers, so call the service it uses.
        client.portal.call(
            lambda: client.app.state.signal_service.acknowledge_signal(
                signal.signal_id, actor="tester", publish_event=False
            )
        )
    with TestClient(create_app(settings)) as client:
        again = client.app.state.signal_service.engine.lifecycle.get(signal.signal_id)
        assert again.lifecycle_status == SignalLifecycleStatus.ACKNOWLEDGED
        assert again.acknowledged_by == "tester"


def test_monitoring_providers_uses_the_real_registry(client: TestClient) -> None:
    res = client.get("/api/v1/monitoring/providers")
    assert res.status_code == 200, res.text
    assert "BINANCE" in res.text


def test_replays_do_not_share_the_live_engines(client: TestClient) -> None:
    state = client.app.state
    first, second = (state.replay_service._orchestration_for(uuid4()) for _ in range(2))
    engines = {id(s.engines) for s in (state.orchestration_service, first, second)}
    assert len(engines) == 3
    assert first.session_factory is None
    assert isinstance(state.monitoring_service, PipelineMonitoringService)


def _envelope(payload: dict) -> StandardEventEnvelope:
    return StandardEventEnvelope(
        event_id=str(uuid4()),
        event_type="market.trade",
        producer="BINANCE",
        provider_code="BINANCE",
        market="CRYPTO",
        occurred_at=datetime.fromisoformat(payload["source_timestamp"]),
        idempotency_key=str(uuid4()),
        payload=payload,
    )


@needs_test_db
async def test_a_trade_that_failed_to_save_can_be_retried(db, monkeypatch) -> None:
    svc = _service(db)
    sched = WindowSchedulerService(policy_service=svc.policy_service, orchestration_service=svc)
    env = _envelope(_payload("TEST-A", 0, 0))

    async def broken(*_args: object, **_kwargs: object) -> None:
        raise ConnectionError("database is down")

    async def send() -> None:
        await sched.process_incoming_event(envelope=env, publish_event=False, raise_on_failure=True)

    with monkeypatch.context() as m:
        # First only the trade fails to save, then the run record fails too.
        m.setattr(type(svc.engines.trade_flow), "process_trade", broken)
        with pytest.raises(PermanentDeliveryError):
            await send()
        m.setattr(svc, "_persist_run", broken)
        with pytest.raises(ConnectionError):
            await send()
    await send()

    [window] = svc.engines.order_flow.aggregator.list_aggregates(timeframe="1m")
    assert window.total_trade_count == 1
    async with db() as s:
        assert await s.scalar(select(func.count()).select_from(TradeFlowObservation)) == 1


@needs_test_db
async def test_a_window_that_failed_to_save_is_still_scored_on_retry(db, monkeypatch) -> None:
    svc = _service(db)
    for n in range(8):
        p = _payload("TEST-A", 0, n)
        await svc.run_pipeline(context=_ctx(p), initial_payload=p, persist=True)
    closing = _payload("TEST-A", 1, 0)

    async def broken(*_args: object, **_kwargs: object) -> None:
        raise ConnectionError("database is down")

    with monkeypatch.context() as m:
        m.setattr(type(svc.engines.order_flow), "save_aggregate", broken)
        failed = await svc.run_pipeline(context=_ctx(closing), initial_payload=closing, persist=True)
    assert failed.state == PipelineState.PARTIALLY_FAILED
    retried = await svc.run_pipeline(context=_ctx(closing), initial_payload=closing, persist=True)
    assert retried.state == PipelineState.COMPLETED
    async with db() as s:
        assert await s.scalar(select(func.count()).select_from(MarketFlowAggregate)) == 1
        orphans = await s.scalar(
            select(func.count())
            .select_from(MarketPipelineStageRun)
            .where(MarketPipelineStageRun.pipeline_run_id.not_in(select(MarketPipelineRun.id)))
        )
        assert orphans == 0


async def test_a_personal_trade_does_not_make_the_shared_one_a_duplicate() -> None:
    svc = _service()
    p = _payload("TEST-A", 0, 0)
    personal = _ctx(
        p,
        event_id="personal-event",
        access_scope=DataAccessScope.PERSONAL,
        data_classification=DataClassification.PERSONAL_RESTRICTED,
    )
    await svc.run_pipeline(context=personal, initial_payload=p)
    await svc.run_pipeline(context=_ctx(p), initial_payload=p)
    [window] = svc.engines.order_flow.aggregator.list_aggregates(timeframe="1m")
    assert window.total_trade_count == 1


async def test_restarted_and_cancelled_replays_drop_their_old_engines(client: TestClient, monkeypatch) -> None:
    replay = client.app.state.replay_service
    replay_id = uuid4()
    job = SimpleNamespace(state=ReplayState.FAILED, completed_at=None)
    monkeypatch.setattr(replay, "_require_job", lambda _id: job)

    async def no_run(_id, **_kwargs):
        return job

    monkeypatch.setattr(replay, "execute_job", no_run)
    for action in (replay.restart_job, replay.cancel_job):
        old = replay._orchestration_for(replay_id)
        await action(replay_id)
        assert replay._orchestration_for(replay_id) is not old
