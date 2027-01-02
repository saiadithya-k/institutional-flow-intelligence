"""Batch saving, quiet windows, saved history, live feeds and the starter list."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from uuid import uuid4

import pytest
from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.market_data.aggregation.models import MarketSectorClassification
from app.market_data.flow.enums import AggregateStatus
from app.market_data.flow.models import MarketFlowAggregate, TradeFlowObservation
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.live.trade_feed import LiveTradeFeedService
from app.market_data.orchestration import service as orchestration_service
from app.market_data.orchestration.models import PipelineStateHistory
from app.market_data.orchestration.state_store import HISTORY_LIMITS, prune_history, restore_engines
from app.market_data.providers.alpaca.websocket import AlpacaWebSocketManager
from app.market_data.providers.binance.websocket import BinanceWebSocketManager
from app.market_data.reference.loader import load_starter_list, read_starter_list
from app.market_data.scheduler.schemas import SchedulerConfig
from app.market_data.scheduler.service import WindowSchedulerService
from app.market_data.scheduler.worker import SupervisedStreamWorker
from tests.conftest import make_test_policy_service
from tests.test_pipeline_engine_stages import (
    MINUTES,
    START,
    _ctx,
    _feed,
    _payload,
    _service,
    db,  # noqa: F401
    needs_test_db,
)

REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/15")
AFTER_ONE_MINUTE = START + timedelta(minutes=1, seconds=11)


def _envelope(payload: dict) -> StandardEventEnvelope:
    return StandardEventEnvelope(
        event_type="market.trade",
        producer="BINANCE",
        provider_code="BINANCE",
        market="CRYPTO",
        occurred_at=datetime.fromisoformat(payload["source_timestamp"]),
        idempotency_key=payload["exchange_trade_id"],
        payload=payload,
    )


@pytest.fixture
async def redis():
    client = Redis.from_url(REDIS_URL, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
async def worker_setup(db, redis):  # noqa: F811
    svc = _service(db)
    backbone = EventBackboneService(redis_client=redis, policy_service=svc.policy_service)
    sched = WindowSchedulerService(policy_service=svc.policy_service, orchestration_service=svc)
    stream = f"ifi:stream:test.{uuid4().hex}"

    async def on_event(env: StandardEventEnvelope) -> None:
        await sched.process_incoming_event(
            envelope=env, publish_event=False, raise_on_failure=True, hold_results=True
        )

    worker = SupervisedStreamWorker(
        worker_id="test-worker",
        stream_name=stream,
        group_name="test-group",
        backbone=backbone,
        on_event=on_event,
        config=SchedulerConfig(batch_size=50, pending_claim_idle_ms=100, poll_interval_seconds=0.05),
        save_batch=svc.save_held_results,
        on_idle=svc.close_quiet_windows,
        trim_stream=True,
    )
    yield svc, backbone, worker, stream
    await redis.delete(stream)


@pytest.fixture
async def starter_list(db):  # noqa: F811
    """Load the list, then remove only the rows it added."""
    async with db() as s:
        await load_starter_list(s)
    yield
    async with db() as s:
        await s.execute(text("TRUNCATE market_sector_classifications, trade_flow_observations CASCADE"))
        await s.execute(text("DELETE FROM instruments WHERE metadata->>'source' = 'IFI_STARTER_LIST'"))
        await s.commit()


async def _saved(factory, model=TradeFlowObservation) -> int:
    async with factory() as s:
        return await s.scalar(select(func.count()).select_from(model))


@needs_test_db
async def test_a_batch_is_saved_before_it_is_acknowledged(db, worker_setup, monkeypatch) -> None:  # noqa: F811
    svc, backbone, worker, stream = worker_setup
    for n in range(6):
        await backbone.publish(stream_name=stream, envelope=_envelope(_payload("TEST-A", 0, n)))

    real = orchestration_service.insert_trades

    async def database_down(session, rows):
        raise OperationalError("insert", {}, Exception("database is down"))

    monkeypatch.setattr(orchestration_service, "insert_trades", database_down)
    with pytest.raises(OperationalError):
        await worker.run_once()
    pending = await backbone.consumer_manager.inspect_pending(stream_name=stream, group_name="test-group")
    assert pending["pending_count"] == 6 and await _saved(db) == 0

    # When the database is back, everything is saved once and nothing is lost.
    monkeypatch.setattr(orchestration_service, "insert_trades", real)
    await asyncio.sleep(0.15)
    await worker.run_once()
    pending = await backbone.consumer_manager.inspect_pending(stream_name=stream, group_name="test-group")
    assert pending["pending_count"] == 0 and await _saved(db) == 6
    [window] = svc.engines.order_flow.aggregator.list_aggregates(timeframe="1m")
    assert window.total_trade_count == 6
    assert backbone.processor.dlq_records == []


@needs_test_db
async def test_trades_are_saved_before_their_window(db, worker_setup, monkeypatch) -> None:  # noqa: F811
    svc, backbone, worker, stream = worker_setup
    seen: list[int] = []
    order_flow = type(svc.engines.order_flow)
    save_aggregate = order_flow.save_aggregate

    async def check(self, agg):
        seen.append(await _saved(db))
        return await save_aggregate(self, agg)

    monkeypatch.setattr(order_flow, "save_aggregate", check)
    for p in (_payload("TEST-A", 0, 0), _payload("TEST-A", 0, 2), _payload("TEST-A", 1, 0)):
        await backbone.publish(stream_name=stream, envelope=_envelope(p))
    await worker.run_once()
    assert seen == [3] and await _saved(db, MarketFlowAggregate) == 1


@needs_test_db
async def test_holding_results_saves_the_same_data(db, worker_setup) -> None:  # noqa: F811
    """The worker's batches must leave the same results as saving after every trade."""

    async def results(factory):
        svc = _service(factory)
        counts = await restore_engines(factory, svc.engines)
        e = svc.engines
        scores = {
            (s.provider_instrument_key, s.timeframe, s.window_start): (s.buying_strength, s.selling_strength)
            for key in ("TEST-A", "TEST-B")
            for s in e.flow_strength.engine.get_instrument_history(key)
        }
        boards = {
            s.leaderboard_id: (s.evaluation_cutoff, [(x.entity_id, x.rank, x.ranking_score) for x in s.entries])
            for s in e.leaderboard.engine.list_snapshots()
        }
        async with factory() as s:
            entries = await s.scalar(text("SELECT count(*) FROM market_flow_leaderboard_entries"))
            snapshots = await s.scalar(text("SELECT count(*) FROM market_flow_leaderboard_snapshots"))
        kinds = {k: v for k, v in counts.items() if k != "analyzed_window"}
        return scores, boards, entries, snapshots, kinds

    await _feed(_service(db), ["TEST-A", "TEST-B"], persist=True)
    one_by_one = await results(db)
    async with db() as s:
        tables = "trade_flow_observations, market_flow_aggregates, market_flow_signals, pipeline_state_snapshots, "
        tables += "pipeline_state_history, market_flow_leaderboard_snapshots, market_flow_leaderboard_entries"
        await s.execute(text(f"TRUNCATE {tables} CASCADE"))
        await s.commit()
    svc, backbone, worker, stream = worker_setup
    worker.on_idle = None
    total = 0
    for minute in range(MINUTES):
        for n in range(8):
            for key in ("TEST-A", "TEST-B"):
                await backbone.publish(stream_name=stream, envelope=_envelope(_payload(key, minute, n)))
                total += 1
    done = 0
    while done < total:
        done += await worker.run_once()
    assert backbone.processor.dlq_records == []
    assert await results(db) == one_by_one
    assert one_by_one[0] and one_by_one[1] and one_by_one[2]


@needs_test_db
async def test_one_bad_row_does_not_lose_the_others(db) -> None:  # noqa: F811
    svc = _service(db)
    for n in range(3):
        p = _payload("TEST-A", 0, n)
        await svc.run_pipeline(context=_ctx(p), initial_payload=p, hold_results=True)
    svc._held.trades[1]["instrument_id"] = 2_000_000_000  # No such instrument.
    await svc.save_held_results()
    assert await _saved(db) == 2 and svc.rejected_trades == 1 and svc._held.trades == []


@needs_test_db
async def test_finished_messages_are_deleted_but_waiting_ones_are_not(redis) -> None:
    backbone = EventBackboneService(redis_client=redis, policy_service=make_test_policy_service(["BINANCE"]))
    manager, stream = backbone.consumer_manager, f"ifi:stream:test.{uuid4().hex}"
    try:
        await manager.ensure_consumer_group(stream_name=stream, group_name="g")
        for n in range(400):
            await backbone.publish(stream_name=stream, envelope=_envelope(_payload("TEST-A", 0, n)))
        read = await manager.read_batch(stream_name=stream, group_name="g", consumer_name="c", count=300)
        await manager.acknowledge(
            stream_name=stream, group_name="g", stream_id=[i for i, _ in read if i != read[250][0]]
        )
        await manager.trim_acknowledged(stream_name=stream)
        left = [i for i, _ in await redis.xrange(stream)]
        assert read[250][0] in left and len(left) < 400
        rest = await manager.read_batch(stream_name=stream, group_name="g", consumer_name="c", count=300)
        assert len(rest) == 100
    finally:
        await redis.delete(stream)


async def test_a_quiet_window_is_closed_by_the_timer() -> None:
    svc = _service()
    for n in range(8):
        p = _payload("TEST-A", 0, n)
        await svc.run_pipeline(context=_ctx(p), initial_payload=p)
    scores = svc.engines.flow_strength.engine

    # Not before the waiting time after the window's end is over.
    assert await svc.close_quiet_windows(START + timedelta(minutes=1, seconds=5)) == []
    [run] = await svc.close_quiet_windows(AFTER_ONE_MINUTE)
    assert run.failure_reason is None
    [score] = scores.get_instrument_scores("TEST-A")
    assert score.timeframe == "1m" and score.window_start == START
    [window] = svc.engines.order_flow.aggregator.list_aggregates(timeframe="1m")
    assert window.status == AggregateStatus.FINAL and window.total_trade_count == 8

    # It is analyzed once, and the next trade does not analyze it again.
    assert await svc.close_quiet_windows(AFTER_ONE_MINUTE) == []
    p = _payload("TEST-A", 3, 0)
    run = await svc.run_pipeline(context=_ctx(p), initial_payload=p)
    assert "No time window closed" in [s.skip_reason for s in run.stages][4]
    assert len(scores.get_instrument_history("TEST-A", timeframe="1m")) == 1


async def test_a_trade_after_the_timer_opens_the_window_again() -> None:
    svc = _service()
    p = _payload("TEST-A", 0, 0)
    await svc.run_pipeline(context=_ctx(p), initial_payload=p)
    await svc.close_quiet_windows(AFTER_ONE_MINUTE)
    late = _payload("TEST-A", 0, 9)
    await svc.run_pipeline(context=_ctx(late), initial_payload=late)
    [run] = await svc.close_quiet_windows(AFTER_ONE_MINUTE)
    assert run.failure_reason is None
    [window] = svc.engines.order_flow.aggregator.list_aggregates(timeframe="1m")
    assert window.status == AggregateStatus.FINAL and window.total_trade_count == 2


async def test_a_failed_timed_close_is_tried_again(monkeypatch) -> None:
    svc = _service()
    p = _payload("TEST-A", 0, 0)
    await svc.run_pipeline(context=_ctx(p), initial_payload=p)
    engine = type(svc.engines.institutional)
    real = engine.process_window

    async def fail(self, **kwargs):
        raise RuntimeError("temporary")

    monkeypatch.setattr(engine, "process_window", fail)
    [run] = await svc.close_quiet_windows(AFTER_ONE_MINUTE)
    assert run.failure_reason == "temporary"
    monkeypatch.setattr(engine, "process_window", real)
    assert await svc.close_quiet_windows(AFTER_ONE_MINUTE) == []  # Waits before the next try.
    [run] = await svc.close_quiet_windows(AFTER_ONE_MINUTE + timedelta(seconds=31))
    assert run.failure_reason is None
    assert svc.engines.flow_strength.engine.get_instrument_scores("TEST-A")


async def test_an_event_cannot_pretend_to_be_a_window_close() -> None:
    svc = _service()
    p = {**_payload("TEST-A", 0, 0), "__window_close__": {"x": 1}}
    run = await svc.run_pipeline(context=_ctx(p), initial_payload=p)
    assert run.failure_reason is None
    assert len(svc.engines.order_flow.aggregator.list_aggregates(timeframe="1m")) == 1


@needs_test_db
async def test_history_and_timer_state_survive_a_restart(db) -> None:  # noqa: F811
    live = _service(db)
    await _feed(live, ["TEST-A"], persist=True)
    await live.close_quiet_windows(START + timedelta(minutes=MINUTES, seconds=11))
    restarted = _service(db)
    counts = await restore_engines(db, restarted.engines)
    assert counts["analyzed_window"] >= 1

    def dump(items):
        return [i.model_dump(mode="json") for i in items]

    old, new = live.engines, restarted.engines
    before = dump(old.flow_strength.engine.get_instrument_history("TEST-A", timeframe="1m"))
    assert len(before) == MINUTES
    assert dump(new.flow_strength.engine.get_instrument_history("TEST-A", timeframe="1m")) == before
    for read in (
        lambda e: e.confirmation.engine.get_instrument_history("TEST-A"),
        lambda e: e.aggregation.engine.get_history(),
        lambda e: e.leaderboard.engine.get_snapshot_history(
            next(s.leaderboard_id for s in old.leaderboard.engine.list_snapshots() if s.timeframe == "1m")
        ),
    ):
        assert len(dump(read(old))) > 1
        assert sorted(map(str, dump(read(new)))) == sorted(map(str, dump(read(old))))
    # The window the timer closed is not analyzed again after the restart.
    assert await restarted.close_quiet_windows(START + timedelta(minutes=MINUTES, seconds=11)) == []


@needs_test_db
async def test_totals_are_exact_when_only_the_newest_trades_are_replayed(db, monkeypatch) -> None:  # noqa: F811
    from app.market_data.orchestration import state_store

    live = _service(db)
    runs = await _feed(live, ["TEST-A", "TEST-B"], persist=True)
    monkeypatch.setattr(state_store, "MAX_REPLAYED_TRADES", 0)
    monkeypatch.setattr(state_store, "MIN_REPLAYED_PER_INSTRUMENT", 11)
    restarted = _service(db)
    counts = await restore_engines(db, restarted.engines)
    assert counts["trade"] == 22 < len(runs)

    def totals(svc):
        items = svc.engines.order_flow.aggregator.list_aggregates()
        return {(a.provider_instrument_key, a.timeframe, a.window_start): a.model_dump() for a in items}

    assert totals(restarted) == totals(live)
    # A trade in the open minute, a late one and one in the next minute are all added to those totals.
    for minute, n in ((MINUTES - 1, 9), (MINUTES - 3, 9), (MINUTES, 0)):
        p = _payload("TEST-A", minute, n)
        for svc in (live, restarted):
            run = await svc.run_pipeline(context=_ctx(p), initial_payload=p, persist=False)
            assert run.failure_reason is None

    def numbers(svc):
        return {
            key: (w["total_trade_count"], w["volume_delta"], w["total_trade_value"], w["high_price"], w["low_price"])
            for key, w in totals(svc).items()
        }

    assert numbers(restarted) == numbers(live)


@needs_test_db
async def test_old_history_is_deleted(db, monkeypatch) -> None:  # noqa: F811
    await _feed(_service(db), ["TEST-A"], persist=True)
    monkeypatch.setitem(HISTORY_LIMITS, "score", 3)
    async with db() as s:
        newest = await s.scalar(select(func.max(PipelineStateHistory.as_of)))
    assert await prune_history(db) > 0
    async with db() as s:
        rows = (
            await s.execute(
                select(PipelineStateHistory.state_key, func.count(), func.max(PipelineStateHistory.as_of))
                .where(PipelineStateHistory.kind == "score")
                .group_by(PipelineStateHistory.state_key)
            )
        ).all()
    assert max(n for _, n, _ in rows) == 3 and max(t for _, _, t in rows) == newest


# --- Live feeds ---


class _FakeSocket:
    def __init__(self, messages: list[str]) -> None:
        self.messages, self.sent = messages, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def send(self, text_: str) -> None:
        self.sent.append(json.loads(text_))

    async def recv(self) -> str:
        if self.messages:
            return self.messages.pop(0)
        await asyncio.sleep(3600)
        raise AssertionError


def _settings(**extra) -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=os.environ["IFI_TEST_DATABASE_URL"],
        REDIS_URL=REDIS_URL,
        **extra,
    )


class _Published:
    def __init__(self) -> None:
        self.items: list[StandardEventEnvelope] = []

    async def publish(self, *, stream_name: str, envelope: StandardEventEnvelope) -> str:
        assert stream_name == "ifi:stream:market.raw"
        self.items.append(envelope)
        return "1-0"


def _feeds(factory, backbone, *, approved, binance=(), alpaca=(), **settings):
    sockets = {"binance": _FakeSocket(list(binance)), "alpaca": _FakeSocket(list(alpaca))}
    calls: list[str] = []

    def connect(name):
        def _connect(url, **kwargs):
            calls.append(url)
            return sockets[name]

        return _connect

    svc = LiveTradeFeedService(
        settings=_settings(**settings),
        policy_service=make_test_policy_service(approved),
        event_backbone=backbone,
        session_factory=factory,
        binance_ws=BinanceWebSocketManager(connect_fn=connect("binance")),
        alpaca_ws=AlpacaWebSocketManager(api_key="k", api_secret="s", connect_fn=connect("alpaca")),
    )
    return svc, sockets, calls


NOW_MS = 1_766_000_000_123
BINANCE_TRADE = {"stream": "btcusdt@trade", "data": {"e": "trade", "s": "BTCUSDT", "t": 77, "p": "101.5", "q": "0.25", "T": NOW_MS, "m": True}}  # fmt: skip
ALPACA_MESSAGES = [
    {"T": "q", "S": "AAPL", "bp": 199.9, "ap": 200.1, "t": "2026-01-05T15:00:00.000000001Z"},
    {"T": "t", "S": "AAPL", "i": 5, "x": "V", "p": 200.1, "s": 10, "t": "2026-01-05T15:00:01.123456789Z"},
]


@needs_test_db
async def test_unapproved_or_switched_off_feeds_never_connect(db) -> None:  # noqa: F811
    svc, _, calls = _feeds(db, _Published(), approved=[], BINANCE_ENABLED=True, ALPACA_ENABLED=False)
    await svc.start()
    states = {f["provider_code"]: (f["state"], f["reason"]) for f in svc.status()}
    await svc.stop()
    assert states["BINANCE"][0] == "BLOCKED" and "UNVERIFIED" in states["BINANCE"][1]
    assert states["ALPACA"][0] == "OFF" and calls == []


@needs_test_db
async def test_live_trades_reach_the_stream_with_the_right_details(db, starter_list) -> None:  # noqa: F811
    published = _Published()
    svc, sockets, _ = _feeds(
        db,
        published,
        approved=["BINANCE", "ALPACA"],
        binance=[json.dumps(BINANCE_TRADE), json.dumps(BINANCE_TRADE), '{"data": {"e": "trade", "s": "BTCUSDT"}}'],
        alpaca=[json.dumps(ALPACA_MESSAGES)],
        BINANCE_ENABLED=True,
        ALPACA_ENABLED=True,
    )
    await svc.start()
    for _ in range(100):
        if len(published.items) >= 2:
            break
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.05)
    connected = [f["connected"] for f in svc.status()]
    await svc.stop()
    assert connected == [True, True]
    assert sockets["alpaca"].sent[1]["trades"] == ["AAPL", "MSFT", "SPY"]

    by_provider = {e.provider_code: e for e in published.items}
    assert len(published.items) == 2  # The repeated and the unreadable message were skipped.
    b, a = by_provider["BINANCE"], by_provider["ALPACA"]
    assert (b.market, b.payload["exchange"], b.payload["currency"]) == ("CRYPTO", "BINANCE", "USDT")
    assert b.payload["is_buyer_maker"] is True and b.payload["trade_price"] == "101.5"
    assert b.occurred_at == datetime.fromtimestamp(NOW_MS / 1000, tz=timezone.utc)
    assert (a.market, a.payload["exchange"]) == ("UNITED_STATES", "NASDAQ")
    assert (a.payload["bid_price_at_trade"], a.payload["ask_price_at_trade"]) == ("199.9", "200.1")
    async with db() as s:
        symbols = dict((await s.execute(select(Instrument.symbol, Instrument.id))).tuples().all())
    assert b.instrument_id == symbols["BTCUSDT"] and a.instrument_id == symbols["AAPL"]


@needs_test_db
async def test_a_live_trade_goes_all_the_way_to_a_paper_price(db, redis, monkeypatch, starter_list) -> None:  # noqa: F811
    from app.market_data.live import trade_feed
    from app.paper_trading.pricing import PaperPriceService
    from app.risk.enums import OrderSide

    stream = f"ifi:stream:test.{uuid4().hex}"
    monkeypatch.setattr(trade_feed, "RAW_TRADE_STREAM", stream)
    svc = _service(db, allow_synthetic=False)
    backbone = EventBackboneService(redis_client=redis, policy_service=svc.policy_service)
    sched = WindowSchedulerService(policy_service=svc.policy_service, orchestration_service=svc)
    feeds, _, _ = _feeds(db, backbone, approved=["BINANCE"], BINANCE_ENABLED=True)
    feed = feeds.feeds["BINANCE"]
    feed.listings = await feeds._load_listings(feed)
    now = datetime.now(timezone.utc)
    trade = {**BINANCE_TRADE["data"], "T": int(now.timestamp() * 1000)}
    await feeds.on_binance_message({"data": trade})

    async def on_event(env: StandardEventEnvelope) -> None:
        await sched.process_incoming_event(
            envelope=env, publish_event=False, raise_on_failure=True, hold_results=True
        )

    worker = SupervisedStreamWorker(
        worker_id="w", stream_name=stream, group_name="g", backbone=backbone, on_event=on_event,
        config=SchedulerConfig(), save_batch=svc.save_held_results,
    )  # fmt: skip
    try:
        assert await worker.run_once() == 1
    finally:
        await redis.delete(stream)
    assert backbone.processor.dlq_records == []
    async with db() as s:
        price = await PaperPriceService(policy_service=svc.policy_service).get_price(
            symbol="BTCUSDT", exchange="BINANCE", side=OrderSide.BUY, session=s
        )
    assert float(price.price) == 101.5 and price.sector == "STORE_OF_VALUE" and price.currency == "USDT"


def test_only_supported_providers_can_be_listed_as_accepted() -> None:
    assert _settings().ACCEPTED_PROVIDER_TERMS == []
    assert _settings(ACCEPTED_PROVIDER_TERMS="binance, Alpaca").ACCEPTED_PROVIDER_TERMS == ["BINANCE", "ALPACA"]
    assert _settings(ACCEPTED_PROVIDER_TERMS="UPSTOX").ACCEPTED_PROVIDER_TERMS == ["UPSTOX"]
    with pytest.raises(ValidationError):
        _settings(ACCEPTED_PROVIDER_TERMS="TWELVE_DATA")


# --- Starter list ---


@needs_test_db
async def test_the_starter_list_loads_once_and_keeps_existing_rows(db, starter_list) -> None:  # noqa: F811
    rows = read_starter_list()
    assert len({(r["exchange"], r["symbol"]) for r in rows}) == len(rows)
    async with db() as s:
        await s.execute(text("UPDATE instruments SET name = 'Changed by me' WHERE symbol = 'AAPL'"))
        await s.commit()
        assert await load_starter_list(s) == {"exchanges": 0, "instruments": 0, "sectors": 0}
        assert await s.scalar(select(Instrument.name).where(Instrument.symbol == "AAPL")) == "Changed by me"
        for r in rows:
            found = await s.scalar(
                select(Instrument.id).join(Exchange).where(
                    Exchange.exchange_code == r["exchange"], Instrument.symbol == r["symbol"]
                )
            )
            assert found, r
        await s.execute(text("UPDATE instruments SET name = 'Apple Inc.' WHERE symbol = 'AAPL'"))
        await s.commit()
        sectors = await s.scalar(select(func.count()).select_from(MarketSectorClassification))
    assert sectors == sum(1 for r in rows if r["sector"])
    engines = _service().engines
    await restore_engines(db, engines)
    found = engines.aggregation.engine.classification_registry.resolve_as_of(
        provider_instrument_key="TCS", market="INDIA", as_of=datetime.now(timezone.utc)
    )
    assert found.sector_name == "Information Technology"


# --- First administrator ---


@needs_test_db
async def test_make_admin_gives_an_existing_account_full_access(db) -> None:  # noqa: F811
    from app.security.make_admin import make_admin
    from app.security.models import SecurityAuditLogModel, SecurityUserModel, SecurityUserRoleModel
    from app.security.service import SecurityService

    service, name = SecurityService(settings=_settings()), f"admin_{uuid4().hex[:8]}"
    user_id = uuid4()
    async with db() as s:
        s.add(SecurityUserModel(user_id=user_id, email=f"{name}@test.local", username=name, password_hash="x"))
        await s.commit()
        for _ in range(2):  # Running it twice is harmless.
            await make_admin(name, session=s, service=service)
        user = await s.scalar(select(SecurityUserModel).where(SecurityUserModel.user_id == user_id))
        roles = await s.scalar(
            select(func.count()).select_from(SecurityUserRoleModel).where(SecurityUserRoleModel.user_id == user_id)
        )
        audit = await s.scalar(
            select(func.count())
            .select_from(SecurityAuditLogModel)
            .where(SecurityAuditLogModel.target_user_id == user_id)
        )
        assert user.is_super_admin and roles == 1 and audit == 2
        with pytest.raises(ValueError, match="no account"):
            await make_admin("nobody_here", session=s, service=service)
        await s.delete(user)
        await s.commit()
