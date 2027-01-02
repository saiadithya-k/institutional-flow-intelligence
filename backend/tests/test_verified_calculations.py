"""Regression tests for calculation errors found when the existing code was checked."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.agents.operational import DataQualityAgent, InstitutionalFlowAgent, MarketDataAgent
from app.agents.schemas import AgentExecutionInput
from app.backtesting.engine import run_deterministic_backtest
from app.backtesting.enums import PositionSizingMethod, SignalDirection
from app.backtesting.schemas import BacktestConfigRequest, BacktestRunRequest, HistoricalSignalInput
from app.backtesting.service import BacktestingService
from app.backtesting.signal_evaluation import evaluate_institutional_signals
from app.backtesting.validation import ValidatedHistoricalDataset
from app.core.exceptions import IFIException
from app.fundamental.calculators.base import FactInput
from app.fundamental.calculators.registry import FundamentalCalculationEngine
from app.fundamental.enums import AccountingScope, PeriodType
from app.market_data.quality.quality_engine import MarketDataQualityEngine
from app.paper_trading.schemas import TransactionCostConfig
from tests.conftest import make_test_policy_service
from tests.test_backtesting_m3_7 import TEST_PG_URL, _policy, _settings, _synthetic_candles
from tests.test_institutional_surveillance import _build_isolated_service, _seed_instrument_signal

T0 = datetime(2026, 1, 1, 9, 15, tzinfo=timezone.utc)


def _dataset(candles: dict, signals: dict) -> ValidatedHistoricalDataset:
    return ValidatedHistoricalDataset(
        candles_by_symbol=candles, signals_by_symbol=signals, data_coverage_pct=100.0, warnings=[],
        duplicate_candles_removed=0, duplicate_signals_removed=0, out_of_order_corrected=False,
    )


def _config(symbols: list[str], **extra) -> BacktestConfigRequest:
    return BacktestConfigRequest(
        **{
            "name": "t", "symbols": symbols, "start_time": T0, "end_time": T0 + timedelta(days=40),
            "initial_capital": Decimal("100000"), "position_sizing_method": PositionSizingMethod.FIXED_QUANTITY,
            "fixed_quantity": Decimal("10"), **extra,
        }
    )


def _signal(symbol: str, at: datetime, direction=SignalDirection.BULLISH) -> HistoricalSignalInput:
    return HistoricalSignalInput(symbol=symbol, signal_timestamp=at, direction=direction, strength_score=80)


def test_a_trade_that_only_covers_its_exit_fee_is_a_loss() -> None:
    # Bought at 100 and sold at 100.15. Each side costs 0.10, so the trade loses money.
    candles = _synthetic_candles(count=6, closes=[100, 100, 100.15, 100.15, 100.15, 100.15])
    cfg = _config(
        ["RELIANCE"], exit_after_bars=1,
        cost_config=TransactionCostConfig(slippage_bps=Decimal("0"), fee_bps=Decimal("10"), min_fee=Decimal("0")),
    )
    out = run_deterministic_backtest(
        config=cfg, dataset=_dataset({"RELIANCE": candles}, {"RELIANCE": [_signal("RELIANCE", candles[0].close_time)]})
    )
    assert out.performance.total_trades == 1
    assert out.performance.win_rate == 0.0
    closed = sum(float(t["realized_pnl"]) for t in out.trades)
    assert closed == pytest.approx(out.performance.absolute_pnl, abs=0.001)  # Trades explain the whole result.


def test_two_stocks_give_one_portfolio_value_per_bar() -> None:
    a, b = _synthetic_candles("AAA", 20), _synthetic_candles("BBB", 20)
    out = run_deterministic_backtest(
        config=_config(["AAA", "BBB"]), dataset=_dataset({"AAA": a, "BBB": b}, {"AAA": [_signal("AAA", a[2].close_time)]})
    )
    assert len(out.equity_curve) == 20
    assert len({p["timestamp"] for p in out.equity_curve}) == 20
    assert len(out.regime_observations) == 40


def test_order_size_does_not_use_another_stocks_future_close() -> None:
    # AAA is held and jumps at the close of bar 3. BBB is bought at the open of bar 3, before that jump.
    def run(jump: float) -> Decimal:
        a = _synthetic_candles("AAA", 5, closes=[100] * 5)
        a[3] = a[3].model_copy(update={"close": Decimal(str(jump)), "high": Decimal("1000")})
        b = _synthetic_candles("BBB", 5, closes=[50] * 5)
        cfg = _config(
            ["AAA", "BBB"], position_sizing_method=PositionSizingMethod.PCT_OF_EQUITY,
            position_size_pct=Decimal("0.5"), exit_after_bars=50,
        )
        out = run_deterministic_backtest(
            config=cfg,
            dataset=_dataset(
                {"AAA": a, "BBB": b},
                {"AAA": [_signal("AAA", a[0].close_time)], "BBB": [_signal("BBB", b[2].close_time)]},
            ),
        )
        return next(t["quantity"] for t in out.trades if t["symbol"] == "BBB")

    assert run(101) == run(900)


def test_signal_regime_uses_only_closed_bars() -> None:
    candles = _synthetic_candles(count=5)
    regimes = {("RELIANCE", c.close_time): f"R{i}" for i, c in enumerate(candles)}
    rows, summary = evaluate_institutional_signals(
        signals_by_symbol={
            "RELIANCE": [
                _signal("RELIANCE", candles[2].close_time),
                _signal("RELIANCE", candles[2].close_time, SignalDirection.NEUTRAL),
            ]
        },
        candles_by_symbol={"RELIANCE": candles},
        regimes_by_symbol_ts=regimes,
    )
    assert rows[0]["regime"] == "R2"  # The entry bar 3 closes after the signal.
    assert summary.by_strength_bucket["70_100"] == {"count": 2, "evaluated": 1, "hits": 1, "hit_rate": 1.0}


async def test_an_idempotency_key_never_shows_another_users_run() -> None:
    engine = create_async_engine(TEST_PG_URL)
    svc = BacktestingService(settings=_settings(), policy_service=_policy())
    candles = _synthetic_candles(count=20)
    req = BacktestRunRequest(
        config=_config(["RELIANCE"]), idempotency_key=f"key-{uuid4().hex}", is_synthetic=True, candles=candles
    )
    owner = uuid4()
    async with AsyncSession(engine) as s:
        first = await svc.execute_run(req=req, session=s, owner_user_id=owner)
        assert (await svc.execute_run(req=req, session=s, owner_user_id=owner)).run_id == first.run_id
        with pytest.raises(IFIException) as err:
            await svc.execute_run(req=req, session=s, owner_user_id=uuid4())
        assert err.value.status_code == 409
        await s.rollback()
    await engine.dispose()


def _quarter(fact_id: int, year: int, q: int, revenue: int) -> FactInput:
    start = date(year, 3 * q - 2, 1)
    end = date(year + (q == 4), 1 if q == 4 else 3 * q + 1, 1) - timedelta(days=1)
    return FactInput(
        fact_id=fact_id, source_filing_id=1, instrument_id=1, concept="REVENUE", value=Decimal(revenue),
        period_type=PeriodType.QUARTERLY, financial_year=str(year), fiscal_quarter=f"Q{q}",
        period_start=start, period_end=end, accounting_scope=AccountingScope.CONSOLIDATED,
    )


def test_yearly_growth_compares_with_last_year_not_the_oldest_year() -> None:
    facts = [_quarter(1, 2023, 1, 50), _quarter(2, 2024, 1, 100), _quarter(3, 2025, 1, 110)]
    res = FundamentalCalculationEngine().evaluate(instrument_id=1, facts=facts)
    growth = {m.metric_id: m.value for m in res.quarterly_metrics}
    assert growth["YOY_QUARTERLY_REVENUE_GROWTH"] == Decimal("10")

    # Last year's quarter is missing: no growth figure is better than a two-year one.
    res = FundamentalCalculationEngine().evaluate(instrument_id=1, facts=[facts[0], facts[2]])
    assert {m.metric_id: m.value for m in res.quarterly_metrics}["YOY_QUARTERLY_REVENUE_GROWTH"] is None


async def test_agents_report_real_data_and_admit_when_there_is_none() -> None:
    svc = _build_isolated_service()
    policy, flow = make_test_policy_service(["ALPACA"]), svc.validator.flow_strength_service
    flow_agent = InstitutionalFlowAgent(flow_scoring_service=flow, policy_service=policy)
    data_agent = MarketDataAgent(flow_scoring_service=flow, policy_service=policy)
    quality_agent = DataQualityAgent(quality_engine=MarketDataQualityEngine(), policy_service=policy)
    for agent in (flow_agent, data_agent, quality_agent):
        await agent.initialize()
        await agent.start()
    inp = AgentExecutionInput(provider_code="FRANKFURTER", market="FX", exchange="FRANKFURTER")

    empty = await flow_agent.execute(inp)
    assert "nothing to review" in empty.warnings[0]
    assert (await quality_agent.execute(inp)).outputs["quality_ok"] is None

    _seed_instrument_signal(svc, instrument_key="AAPL", buying_strength=85.0, selling_strength=10.0)
    res = await flow_agent.execute(inp)
    assert {p["pattern"] for p in res.outputs["patterns"]} == {"INFERRED_ACCUMULATION_CANDIDATE"}
    assert res.outputs["patterns"][0]["instrument"] == "AAPL"
    assert (await data_agent.execute(inp)).outputs["instruments_with_flow_data"] == 1
    assert flow_agent.runtime_metrics.last_output["scores_reviewed"] == 3


async def test_test_data_is_not_counted_as_market_history() -> None:
    from sqlalchemy.dialects import postgresql

    from app.backtesting.service import BacktestingService

    seen: list[str] = []

    class _Result:
        def scalar_one(self) -> int:
            return 0

    class _Session:
        async def execute(self, statement):  # noqa: ANN001, ANN202
            seen.append(str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})))
            return _Result()

    coverage = await BacktestingService.get_instrument_coverage(None, session=_Session())  # type: ignore[arg-type]
    assert coverage["genuine_historical_data_available"] is False
    assert "SYNTHETIC" in seen[0] and "NOT" in seen[0]
