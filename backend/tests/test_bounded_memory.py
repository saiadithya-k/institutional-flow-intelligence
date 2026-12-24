"""Long runs must not keep every trade in memory, and trimming must not change any result."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.core.bounded import RecentKeys
from app.events_backbone.enums import DlqDisposition
from app.events_backbone import idempotency, processor
from app.market_data.flow import aggregation, cumulative_delta
from app.market_data.flow.aggregation import VolumeOrderFlowAggregator
from app.market_data.signals import lifecycle as signal_lifecycle
from tests.test_pipeline_engine_stages import _ctx, _payload, _service

START = datetime(2026, 1, 5, tzinfo=timezone.utc)


async def _trades(minutes: int, per_minute: int = 8) -> list:
    """Classified trades, made by the real classifier."""
    svc = _service().engines.trade_flow
    seen = []
    original = svc.classifier.classify
    svc.classifier.classify = lambda *a, **k: seen.append(original(*a, **k)) or seen[-1]
    from app.market_data.flow.schemas import RawTradeInput

    for minute in range(minutes):
        for n in range(per_minute):
            p = _payload("TEST-A", minute % 26, n, start=START + timedelta(minutes=minute - minute % 26))
            await svc.process_trade(
                RawTradeInput(
                    provider_code="BINANCE",
                    exchange="BINANCE",
                    provider_instrument_key="TEST-A",
                    exchange_trade_id=f"T-{minute}-{n}",
                    trade_price=p["trade_price"],
                    trade_quantity=p["trade_quantity"],
                    is_buyer_maker=p["is_buyer_maker"],
                    currency="USDT",
                    source_timestamp=p["source_timestamp"],
                    received_timestamp=p["received_timestamp"],
                ),
                persist=False,
                publish_event=False,
            )
    return seen


def _totals(agg: VolumeOrderFlowAggregator, tf: str) -> list:
    return [
        w.model_dump()
        for w in agg.list_aggregates(provider_code="BINANCE", instrument_key="TEST-A", timeframe=tf)
    ]


async def test_trimming_trades_keeps_the_same_totals(monkeypatch: pytest.MonkeyPatch) -> None:
    trades = await _trades(60)
    # One trade of the open hour arrives late, long after older trades were dropped.
    late = trades.pop(400)
    trades.append(late)
    full, small = VolumeOrderFlowAggregator(), VolumeOrderFlowAggregator()
    for t in trades:
        for tf in ("1m", "1h"):
            full.ingest_trade(t, timeframe=tf, market="CRYPTO")
    monkeypatch.setattr(aggregation, "MAX_TRADES_PER_WINDOW", 20)
    monkeypatch.setattr(aggregation, "BASELINE_TRADES", 20)
    monkeypatch.setattr(cumulative_delta, "MAX_HISTORY_TRADES", 20)
    for t in trades:
        for tf in ("1m", "1h"):
            small.ingest_trade(t, timeframe=tf, market="CRYPTO")

    assert _totals(small, "1h") == _totals(full, "1h")
    assert _totals(small, "1m") == _totals(full, "1m")
    assert sum(map(len, small._window_trades.values())) < 100 < sum(map(len, full._window_trades.values()))
    assert sum(map(len, small.cvd_tracker._history.values())) < 100


async def test_only_recent_windows_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aggregation, "MAX_WINDOWS_PER_SERIES", 10)
    agg = VolumeOrderFlowAggregator()
    trades = await _trades(30, per_minute=2)
    for t in trades:
        agg.ingest_trade(t, timeframe="1m", market="CRYPTO")
    windows = agg.list_aggregates()
    assert [w.window_start for w in windows] == [START + timedelta(minutes=m) for m in range(20, 30)]
    assert set(agg._windows) == set(agg._window_trades)


async def test_trimming_does_not_change_pipeline_results(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> list:
        svc = _service()
        for minute in range(100):
            for n in range(8):
                p = _payload("TEST-A", minute % 26, n)
                shift = timedelta(minutes=minute - minute % 26)
                p["exchange_trade_id"] = f"T-{minute}-{n}"
                for name in ("source_timestamp", "received_timestamp"):
                    p[name] = (datetime.fromisoformat(p[name]) + shift).isoformat()
                r = await svc.run_pipeline(context=_ctx(p), initial_payload=p)
                assert not r.failure_reason
        history = svc.engines.flow_strength.engine.get_instrument_history("TEST-A")
        kept = sum(map(len, svc.engines.order_flow.aggregator._window_trades.values()))
        return [
            [(s.timeframe, s.window_start, s.buying_strength, s.selling_strength, s.evidence_confidence) for s in history],
            kept,
        ]

    limited, limited_kept = await run()
    monkeypatch.setattr(VolumeOrderFlowAggregator, "_prune", lambda *_: None)
    unlimited, unlimited_kept = await run()
    assert limited == unlimited and len(limited) > 100
    assert limited_kept < unlimited_kept


def test_open_signals_and_unhandled_failures_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(signal_lifecycle, "MAX_SIGNALS", 10)
    manager = signal_lifecycle.SignalLifecycleManager()
    status = signal_lifecycle.SignalLifecycleStatus
    for i in range(30):
        state = status.ACTIVE if i % 10 == 0 else status.EXPIRED
        rec = SimpleNamespace(signal_id=i, fingerprint=str(i), lifecycle_status=state)
        manager._by_id[i] = manager._active_by_fp[str(i)] = rec
        manager.drop_old_signals()
    assert len(manager._by_id) <= 10
    assert {0, 10, 20, 29} <= set(manager._by_id)
    assert set(manager._active_by_fp) == {str(i) for i in manager._by_id}


async def test_failed_event_list_drops_handled_records_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processor, "MAX_DLQ_RECORDS", 3)

    async def ok(*_a: object, **_k: object) -> None: ...

    proc = processor.ReliableEventProcessor(
        consumer_manager=SimpleNamespace(redis=SimpleNamespace(xadd=ok), acknowledge=ok),
        idempotency_service=idempotency.EventIdempotencyService(),
        policy_service=None,
    )

    async def fail(i: int) -> None:
        await proc.process_message(
            stream_name="s", group_name="g", consumer_name="c", stream_id=f"{i}-0",
            raw_fields={"event_id": f"e{i}"}, handler=lambda _e: {},
        )

    for i in range(3):
        await fail(i)
    proc.dlq_records[1] = proc.dlq_records[1].model_copy(update={"disposition": DlqDisposition.REPLAYED})
    await fail(3)
    assert [d.event_id for d in proc.dlq_records] == ["e0", "e2", "e3"]


def test_event_locks_in_use_are_never_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(idempotency, "MAX_RECORDS", 10)
    svc = idempotency.EventIdempotencyService()
    held = svc.get_lock("held")
    held._locked = True
    for i in range(50):
        svc.get_lock(str(i))
    assert svc.get_lock("held") is held
    assert len(svc._locks) <= 12


def test_limits_cover_what_detection_reads() -> None:
    from app.market_data.orchestration.engine_stages import HISTORY_WINDOWS

    assert aggregation.MAX_WINDOWS_PER_SERIES > HISTORY_WINDOWS


def test_recent_keys_forget_only_the_oldest() -> None:
    keys = RecentKeys(limit=3)
    for key in ("a", "b", "c", "c", "d"):
        keys.add(key)
    assert len(keys) == 3
    assert "a" not in keys and all(k in keys for k in ("b", "c", "d"))
