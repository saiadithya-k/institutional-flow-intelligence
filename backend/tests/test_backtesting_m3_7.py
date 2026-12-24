"""Comprehensive tests for M3.7 Institutional-Flow Backtesting & Market Regime Context."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app.backtesting.engine import run_deterministic_backtest
from app.backtesting.enums import BacktestRunStatus, MarketRegimeLabel, PositionSizingMethod, SignalDirection
from app.backtesting.metrics import compute_performance_metrics
from app.backtesting.regimes import classify_regime_at_bar
from app.backtesting.schemas import (
    BacktestConfigRequest,
    BacktestRunRequest,
    HistoricalCandleInput,
    HistoricalSignalInput,
    RegimeConfig,
)
from app.backtesting.service import BacktestingService
from app.backtesting.validation import (
    assert_no_lookahead,
    filter_point_in_time_candles,
    find_next_execution_candle,
    validate_historical_inputs,
)
from app.core.config import Settings
from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.entitlements.registry import ProviderEntitlementRegistry, seed_default_entitlements
from app.main import create_app
from app.paper_trading.enums import PaperOrderStatus, PaperOrderType
from app.paper_trading.schemas import TransactionCostConfig

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")


def _settings() -> Settings:
    return Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL=TEST_REDIS_URL,
        ENABLE_BACKGROUND_WORKERS=False,
        ENABLE_SCHEDULER_JOBS=False,
        ENABLE_LIVE_TRADING=False,
        ENABLE_PAPER_TRADING=True,
    )


def _policy() -> DataAccessPolicyService:
    reg = ProviderEntitlementRegistry()
    seed_default_entitlements(reg)
    return DataAccessPolicyService(reg)


def _synthetic_candles(
    symbol: str = "RELIANCE",
    count: int = 25,
    start: datetime | None = None,
    closes: list[float] | None = None,
) -> list[HistoricalCandleInput]:
    t0 = start or datetime(2026, 1, 1, 9, 15, tzinfo=timezone.utc)
    out: list[HistoricalCandleInput] = []
    for i in range(count):
        ot = t0 + timedelta(days=i)
        ct = ot + timedelta(hours=6)
        px = Decimal(str(closes[i])) if closes is not None else Decimal(str(100 + i * 2))
        out.append(
            HistoricalCandleInput(
                symbol=symbol,
                open_time=ot,
                close_time=ct,
                open=px,
                high=px + Decimal("3"),
                low=px - Decimal("2"),
                close=px + Decimal("1"),
                volume=Decimal("10000"),
                provider_code="NSE_BSE_PUBLIC",
                ingestion_timestamp=ct,
                is_synthetic=True,
            )
        )
    return out


def test_deterministic_identical_runs_accounting_costs_and_partial_fills() -> None:
    t0 = datetime(2026, 1, 1, 9, 15, tzinfo=timezone.utc)
    candles = _synthetic_candles(count=25, start=t0)
    signals = [
        HistoricalSignalInput(
            symbol="RELIANCE",
            signal_timestamp=candles[15].close_time,  # Must execute on bar 16 open, NOT bar 15!
            direction=SignalDirection.BULLISH,
            strength_score=82.0,
            confidence=85.0,
            order_type=PaperOrderType.MARKET,
            available_fill_quantity=Decimal("5"),  # Partial fill
            is_synthetic=True,
        ),
        HistoricalSignalInput(
            symbol="RELIANCE",
            signal_timestamp=candles[18].close_time,
            direction=SignalDirection.BEARISH,
            strength_score=78.0,
            confidence=80.0,
            is_synthetic=True,
        ),
    ]
    cfg = BacktestConfigRequest(
        name="Determinism-Test",
        market="NSE",
        symbols=["RELIANCE"],
        timeframe="1d",
        start_time=t0,
        end_time=t0 + timedelta(days=26),
        initial_capital=Decimal("100000"),
        position_sizing_method=PositionSizingMethod.FIXED_QUANTITY,
        fixed_quantity=Decimal("10"),
        cost_config=TransactionCostConfig(slippage_bps=Decimal("10"), fee_bps=Decimal("5")),
    )
    ds = validate_historical_inputs(
        candles=candles,
        signals=signals,
        symbols=cfg.symbols,
        timeframe=cfg.timeframe,
        start_time=cfg.start_time,
        end_time=cfg.end_time,
        provider_code="NSE_BSE_PUBLIC",
        access_scope=DataAccessScope.TEAM,
        policy_service=_policy(),
    )
    r1 = run_deterministic_backtest(config=cfg, dataset=ds)
    r2 = run_deterministic_backtest(config=cfg, dataset=ds)

    assert r1.performance.model_dump() == r2.performance.model_dump()
    assert r1.equity_curve == r2.equity_curve
    assert len(r1.trades) == 2
    assert r1.trades[0]["status"] == PaperOrderStatus.PARTIALLY_FILLED.value
    assert r1.trades[0]["execution_timestamp"] == candles[16].open_time  # Next-bar open!
    assert r1.trades[0]["fees"] > Decimal("0")
    assert r1.trades[0]["slippage"] > Decimal("0")
    # Accounting invariant: Equity = Cash + MarketValue at every bar
    for pt in r1.equity_curve:
        assert pt["equity"] == pt["cash"] + pt["market_value"]


def test_no_lookahead_bias_and_data_quality_safeguards() -> None:
    t0 = datetime(2026, 1, 1, 9, 15, tzinfo=timezone.utc)
    candles = _synthetic_candles(count=10, start=t0)

    # 1. Future data leakage blocked
    with pytest.raises(IFIException) as exc_info:
        assert_no_lookahead(candles[3].close_time, candles[5].close_time, "candle")
    assert exc_info.value.error_code == "LOOKAHEAD_BIAS_VIOLATION"

    # 2. Point-in-time filter respects ingestion_timestamp
    delayed_candle = candles[2].model_copy(update={"ingestion_timestamp": candles[5].close_time})
    pit = filter_point_in_time_candles([candles[0], candles[1], delayed_candle], as_of=candles[3].close_time)
    assert len(pit) == 2

    # 3. Signal at bar[2].close_time executes on bar[3].open_time, never bar[2]
    nxt = find_next_execution_candle(candles, candles[2].close_time)
    assert nxt is not None and nxt.open_time == candles[3].open_time

    # 4. Duplicate candles, out-of-order timestamps, missing bars, and stale data
    messy = [candles[4], candles[0], candles[0], candles[2]]  # out-of-order, duplicate, missing bars
    ds = validate_historical_inputs(
        candles=messy,
        signals=[],
        symbols=["RELIANCE"],
        timeframe="1d",
        start_time=t0,
        end_time=t0 + timedelta(days=10),
        provider_code="NSE_BSE_PUBLIC",
        access_scope=DataAccessScope.TEAM,
        policy_service=_policy(),
        max_staleness_seconds=60.0,
        reference_now=t0 + timedelta(days=30),
        allow_qualified_run=True,
    )
    assert ds.duplicate_candles_removed == 1
    assert ds.out_of_order_corrected is True
    assert len(ds.warnings) >= 3  # duplicate + out-of-order + stale + incomplete coverage

    # 5. Unauthorized provider fails closed
    with pytest.raises(DataAccessDeniedError):
        validate_historical_inputs(
            candles=candles,
            signals=[],
            symbols=["RELIANCE"],
            timeframe="1d",
            start_time=t0,
            end_time=t0 + timedelta(days=11),
            provider_code="BINANCE",
            access_scope=DataAccessScope.TEAM,
            policy_service=_policy(),
        )


def test_regime_classification_boundaries_and_zero_denom_metrics() -> None:
    cfg = RegimeConfig(short_ma_window=3, long_ma_window=6, volatility_window=4, high_volatility_threshold=0.10)
    # Insufficient data
    lbl, _, _ = classify_regime_at_bar(_synthetic_candles(count=3), cfg)
    assert lbl == MarketRegimeLabel.INSUFFICIENT_DATA

    # Strong bullish
    bull_candles = _synthetic_candles(count=8, closes=[100, 102, 104, 108, 112, 118, 124, 130])
    lbl_bull, _, _ = classify_regime_at_bar(bull_candles, cfg)
    assert lbl_bull == MarketRegimeLabel.STRONG_BULLISH

    # Strong bearish
    bear_candles = _synthetic_candles(count=8, closes=[130, 125, 120, 114, 108, 102, 96, 90])
    lbl_bear, _, _ = classify_regime_at_bar(bear_candles, cfg)
    assert lbl_bear == MarketRegimeLabel.STRONG_BEARISH

    # High volatility
    vol_candles = _synthetic_candles(count=8, closes=[100, 120, 95, 125, 90, 130, 85, 120])
    lbl_vol, _, _ = classify_regime_at_bar(vol_candles, cfg)
    assert lbl_vol == MarketRegimeLabel.HIGH_VOLATILITY_UNCERTAIN

    # Zero-denominator / small-sample metrics
    m = compute_performance_metrics(
        initial_capital=100000.0,
        equity_curve=[{"equity": 100000.0}, {"equity": 100000.0}],
        closed_trades=[],
        all_filled_trades=[],
    )
    assert m.sharpe_ratio is None
    assert m.sortino_ratio is None
    assert m.profit_factor is None
    assert m.historical_var_95 is None
    assert len(m.insufficient_observation_notes) >= 2


def test_backtesting_apis_idempotency_and_safety_boundaries() -> None:
    # Live trading blocked at Settings validator AND BacktestingService boundary
    with pytest.raises(ValidationError):
        Settings(DATABASE_URL=TEST_PG_URL, REDIS_URL=TEST_REDIS_URL, ENABLE_LIVE_TRADING=True)
    svc = BacktestingService(settings=SimpleNamespace(ENABLE_LIVE_TRADING=True))  # type: ignore[arg-type]
    with pytest.raises(IFIException) as exc:
        svc.assert_research_only_boundary()
    assert exc.value.error_code == "LIVE_TRADING_DISABLED"

    app = create_app(_settings())
    t0 = datetime(2026, 1, 1, 9, 15, tzinfo=timezone.utc)
    candles = _synthetic_candles(count=22, start=t0)
    signals = [
        HistoricalSignalInput(
            symbol="RELIANCE",
            signal_timestamp=candles[15].close_time,
            direction=SignalDirection.BULLISH,
            strength_score=75.0,
            is_synthetic=True,
        )
    ]
    idem = f"bt-api-{uuid4().hex[:8]}"

    with TestClient(app) as client:
        assert client.get("/api/v1/backtesting/health").json()["live_trading_enabled"] is False
        cov = client.get("/api/v1/backtesting/instruments/coverage").json()
        assert "shared_market_candles" in cov

        run_payload = {
            "idempotency_key": idem,
            "provider_code": "NSE_BSE_PUBLIC",
            "access_scope": "TEAM",
            "is_synthetic": True,
            "config": {
                "name": "API-Test-Backtest",
                "market": "NSE",
                "symbols": ["RELIANCE"],
                "timeframe": "1d",
                "start_time": t0.isoformat(),
                "end_time": (t0 + timedelta(days=23)).isoformat(),
                "initial_capital": 100000,
            },
            "candles": [c.model_dump(mode="json") for c in candles],
            "signals": [s.model_dump(mode="json") for s in signals],
        }
        r1 = client.post("/api/v1/backtesting/runs", json=run_payload)
        assert r1.status_code == 200
        run_id = r1.json()["run_id"]
        assert r1.json()["status"] in {BacktestRunStatus.COMPLETED.value, BacktestRunStatus.COMPLETED_QUALIFIED.value}

        # Duplicate submission returns same run_id
        r_dup = client.post("/api/v1/backtesting/runs", json=run_payload)
        assert r_dup.status_code == 200
        assert r_dup.json()["run_id"] == run_id

        assert client.get(f"/api/v1/backtesting/runs/{run_id}/performance").status_code == 200
        assert client.get(f"/api/v1/backtesting/runs/{run_id}/trades").status_code == 200
        assert client.get(f"/api/v1/backtesting/runs/{run_id}/equity-curve").status_code == 200
        assert client.get(f"/api/v1/backtesting/runs/{run_id}/drawdown").status_code == 200
        assert client.get(f"/api/v1/backtesting/runs/{run_id}/regimes").status_code == 200
        assert client.get(f"/api/v1/backtesting/runs/{run_id}/signals").status_code == 200
        assert client.post("/api/v1/backtesting/regime-analysis", json={"candles": [c.model_dump(mode="json") for c in candles]}).status_code == 200
