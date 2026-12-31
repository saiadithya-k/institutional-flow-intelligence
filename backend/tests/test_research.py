"""Research tools: they reject strategies that look ahead, find real patterns and are not fooled by chance."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient
import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.backtesting.schemas import HistoricalCandleInput
from app.main import create_app
from app.market_data.flow_scoring.models import MarketFlowStrengthScore
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.timeseries.models import MarketCandle
from app.research.data import ResearchData
from app.research.prediction import build_features, evaluate_learning_agent, evaluate_prediction
from app.research.strategies import STRATEGIES
from app.research.validation import compare_strategies, finds_future_data, validate_detector, wilson
from app.security.dependencies import get_current_user
from tests.test_institutional_surveillance import TEST_PG_URL
from tests.test_owner_only_access import _settings

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _prices(n: int, seed: int, echo: float) -> np.ndarray:
    """A random walk. With `echo` above 0 each move partly repeats the last one, so it can be predicted."""
    noise = np.random.default_rng(seed).normal(0, 0.006, n)
    moves = np.zeros(n)
    for i in range(1, n):
        moves[i] = echo * moves[i - 1] + noise[i]
    return 100 * np.exp(np.cumsum(moves))


def make_data(n: int = 1000, *, seed: int = 1, echo: float = 0.0) -> ResearchData:
    close = _prices(n, seed, echo)
    opens = np.insert(close[:-1], 0, 100.0)
    volume = np.random.default_rng(seed + 1).lognormal(10, 0.5, n)

    def dec(x: float) -> Decimal:
        return Decimal(f"{x:.6f}")

    candles = [
        HistoricalCandleInput(
            symbol="X", open_time=T0 + timedelta(hours=i), close_time=T0 + timedelta(hours=i + 1) - timedelta(milliseconds=1),
            open=dec(opens[i]), close=dec(close[i]), high=dec(max(opens[i], close[i]) * 1.002),
            low=dec(min(opens[i], close[i]) * 0.998), volume=dec(volume[i]), is_synthetic=True,
        )
        for i in range(n)
    ]
    return ResearchData("X", "BINANCE", "CRYPTO", "1h", "TEST", candles, [None] * n, [], 0.0, True)


def test_every_strategy_uses_only_past_data_and_a_cheating_one_is_caught() -> None:
    d = make_data(400)
    for s in STRATEGIES:
        assert not finds_future_data(d, s.positions), s.key

    def cheat(x: ResearchData) -> np.ndarray:
        close = np.array([float(c.close) for c in x.candles])
        return np.append(close[1:] > close[:-1], False)

    assert finds_future_data(d, cheat)


def test_features_do_not_change_when_later_data_is_removed() -> None:
    from app.research.validation import slice_data

    d = make_data(300)
    np.testing.assert_allclose(build_features(slice_data(d, 0, 200)), build_features(d)[:200], rtol=1e-9)


def test_random_prices_give_no_passes_and_no_forecast() -> None:
    d = make_data(1000, seed=3)
    out = compare_strategies(d)
    verdicts = {s["key"]: s.get("verdict") for s in out["strategies"]}
    assert "PASSED" not in verdicts.values()
    failed = next(s for s in out["strategies"] if s.get("verdict") == "FAILED")
    assert failed["reasons"]
    assert next(s for s in out["strategies"] if s["key"] == "flow_detector")["status"] == "NOT_TESTED"
    p = evaluate_prediction(d)
    assert not p["useful"] and p["forecast"] is None and p["reasons"]


def test_a_real_pattern_is_found() -> None:
    d = make_data(1200, echo=0.6)
    p = evaluate_prediction(d, horizon=1)
    assert p["useful"] and p["accuracy_low"] > 0.6 and 0 <= p["forecast"]["chance_of_rise"] <= 1
    assert evaluate_learning_agent(d, runs=5, passes=30)["middle_return_pct"] > 0


def test_costs_are_charged() -> None:
    d = make_data(600)
    cheap = compare_strategies(d, fee_bps=0, slippage_bps=0)["strategies"][4]
    dear = compare_strategies(d, fee_bps=50, slippage_bps=50)["strategies"][4]
    assert cheap["full"]["costs"] == 0 < dear["full"]["costs"]
    assert dear["full"]["return_pct"] < cheap["full"]["return_pct"] == dear["return_without_costs_pct"]


def _score(end: datetime, buying: float, selling: float, delay: float = 2.0) -> MarketFlowStrengthScore:
    return MarketFlowStrengthScore(
        window_start=end - timedelta(hours=1), window_end=end, buying_strength=buying, selling_strength=selling,
        created_at=end + timedelta(seconds=delay),
    )


def test_the_detector_check_measures_direction_false_positives_and_delay() -> None:
    d = make_data(400)
    opens = [float(c.open) for c in d.candles]
    # Signals that know the future: always right about the next bar.
    d.scores = [
        _score(d.candles[i].open_time, *((80, 20) if opens[i + 1] > opens[i] else (20, 80))) for i in range(50, 350)
    ]
    right = validate_detector(d, cost=0.0)
    first = right["horizons"][0]
    assert first["correct_direction"] == 1.0 and first["false_positive_rate"] == 0.0 and first["proven"]
    assert right["median_delay_seconds"] == 2.0

    d.scores = [_score(c.open_time, 80, 20) for c in d.candles[50:350]]  # Always "buying".
    always = validate_detector(d, cost=0.003)
    assert "no proof" in always["conclusion"] and always["persistence"] == 1.0
    assert always["horizons"][0]["false_positive_rate"] > 0.5


def test_wilson_range() -> None:
    assert wilson(50, 100) == (0.4038, 0.5962)
    assert wilson(0, 0) == (0.0, 1.0)


async def test_the_api_uses_stored_candles_and_keeps_results_private() -> None:
    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    symbol = f"R{uuid4().hex[:7].upper()}"
    d = make_data(300)
    async with factory() as s:
        venue = await s.scalar(select(Exchange).where(Exchange.exchange_code == "BINANCE"))
        if venue is None:
            venue = Exchange(
                exchange_code="BINANCE", exchange_name="Binance", market="CRYPTO", country="X", timezone="UTC", currency="USDT"
            )
            s.add(venue)
            await s.flush()
        inst = Instrument(
            exchange_id=venue.id, market="CRYPTO", asset_class="CRYPTO_SPOT", symbol=symbol, trading_symbol=symbol, currency="USDT"
        )
        s.add(inst)
        await s.flush()
        for c in d.candles:
            s.add(
                MarketCandle(
                    instrument_id=inst.id, timeframe="1h", open_time=c.open_time, close_time=c.close_time,
                    provider_code="BINANCE", open=c.open, high=c.high, low=c.low, close=c.close, base_volume=c.volume,
                    quote_volume=c.volume, trade_count=1, exchange_code="BINANCE", original_symbol=symbol,
                )
            )
        await s.commit()
    body = {"kind": "STRATEGIES", "exchange": "BINANCE", "symbol": symbol, "timeframe": "1h"}
    url = "/api/v1/research/runs"
    try:
        with TestClient(create_app(_settings())) as client:
            assert client.post(url, json=body).status_code == 403  # The provider's terms are not accepted.
        app = create_app(_settings(ACCEPTED_PROVIDER_TERMS="BINANCE"))
        with TestClient(app) as client:
            run = client.post(url, json=body).json()
            assert run["data"]["bars"] == 300 and len(run["result"]["strategies"]) == len(STRATEGIES)
            assert client.get(f"{url}/{run['run_id']}").json()["symbol"] == symbol
            assert any(i["symbol"] == symbol for i in client.get("/api/v1/research/coverage").json()["items"])
            assert client.post(url, json={**body, "timeframe": "4h"}).json()["error"]["code"] == "NOT_ENOUGH_HISTORY"

            owner = app.dependency_overrides[get_current_user]

            async def other():
                return (await owner()).model_copy(update={"is_super_admin": False, "user_id": uuid4()})

            app.dependency_overrides[get_current_user] = other
            assert client.get(f"{url}/{run['run_id']}").status_code == 404
            assert client.post(url, json=body).json()["error"]["code"] == "DATA_NOT_PERMITTED"
    finally:
        async with factory() as s:
            await s.execute(delete(MarketCandle).where(MarketCandle.instrument_id == inst.id))
            await s.execute(delete(Instrument).where(Instrument.id == inst.id))
            await s.commit()
        await engine.dispose()
