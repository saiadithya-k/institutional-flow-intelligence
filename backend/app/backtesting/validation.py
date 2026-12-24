"""Historical data quality validation, entitlement enforcement, and look-ahead bias prevention."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.backtesting.schemas import HistoricalCandleInput, HistoricalSignalInput
from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import DataAccessPolicyService


@dataclass(frozen=True)
class ValidatedHistoricalDataset:
    candles_by_symbol: dict[str, list[HistoricalCandleInput]]
    signals_by_symbol: dict[str, list[HistoricalSignalInput]]
    data_coverage_pct: float
    warnings: list[str]
    duplicate_candles_removed: int
    duplicate_signals_removed: int
    out_of_order_corrected: bool


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _timeframe_delta(timeframe: str) -> timedelta:
    tf = timeframe.strip().lower()
    mapping = {
        "1m": timedelta(minutes=1),
        "5m": timedelta(minutes=5),
        "15m": timedelta(minutes=15),
        "1h": timedelta(hours=1),
        "4h": timedelta(hours=4),
        "1d": timedelta(days=1),
    }
    return mapping.get(tf, timedelta(days=1))


def assert_no_lookahead(decision_timestamp: datetime, item_timestamp: datetime, label: str = "data") -> None:
    """Fail closed if an evaluation attempts to read future data."""
    if _ensure_utc(item_timestamp) > _ensure_utc(decision_timestamp):
        raise IFIException(
            status_code=422,
            error_code="LOOKAHEAD_BIAS_VIOLATION",
            message=f"Look-ahead bias blocked: {label} timestamp {item_timestamp.isoformat()} > decision timestamp {decision_timestamp.isoformat()}.",
        )


def filter_point_in_time_candles(
    candles: list[HistoricalCandleInput],
    as_of: datetime,
) -> list[HistoricalCandleInput]:
    """Return only candles whose close_time and ingestion_timestamp are <= as_of."""
    cutoff = _ensure_utc(as_of)
    out: list[HistoricalCandleInput] = []
    for c in candles:
        if _ensure_utc(c.close_time) > cutoff:
            continue
        if c.ingestion_timestamp is not None and _ensure_utc(c.ingestion_timestamp) > cutoff:
            continue
        out.append(c)
    return out


def find_next_execution_candle(
    candles: list[HistoricalCandleInput],
    signal_timestamp: datetime,
) -> HistoricalCandleInput | None:
    """Return the first candle whose open_time >= signal_timestamp (prevents same-bar close lookahead)."""
    sig_ts = _ensure_utc(signal_timestamp)
    for c in candles:
        if _ensure_utc(c.open_time) >= sig_ts:
            return c
    return None


def validate_historical_inputs(
    *,
    candles: list[HistoricalCandleInput],
    signals: list[HistoricalSignalInput],
    symbols: list[str],
    timeframe: str,
    start_time: datetime,
    end_time: datetime,
    provider_code: str,
    access_scope: DataAccessScope,
    policy_service: DataAccessPolicyService | None,
    max_staleness_seconds: float | None = None,
    reference_now: datetime | None = None,
    allow_qualified_run: bool = True,
) -> ValidatedHistoricalDataset:
    """Validate provider entitlements, timestamps, duplicates, missing bars, and staleness."""
    if policy_service is None:
        raise IFIException(
            status_code=403,
            error_code="POLICY_SERVICE_REQUIRED",
            message="DataAccessPolicyService is required for historical backtesting.",
        )
    policy_service.require_access(
        provider_code=provider_code,
        purpose=DataPurpose.BACKTESTING,
        requested_scope=access_scope,
    )

    if not candles:
        raise IFIException(
            status_code=400,
            error_code="NO_HISTORICAL_DATA",
            message="Cannot execute backtest with zero historical candles.",
        )

    start_utc = _ensure_utc(start_time)
    end_utc = _ensure_utc(end_time)
    if end_utc <= start_utc:
        raise IFIException(
            status_code=400,
            error_code="INVALID_TIME_RANGE",
            message="Backtest end_time must be after start_time.",
        )

    warnings: list[str] = []
    dup_candles = 0
    dup_signals = 0
    out_of_order = False

    candles_by_sym: dict[str, list[HistoricalCandleInput]] = {s: [] for s in symbols}
    seen_candle_keys: set[tuple[str, datetime]] = set()
    prev_ts_by_sym: dict[str, datetime] = {}

    for c in candles:
        if c.symbol not in candles_by_sym:
            continue
        ot = _ensure_utc(c.open_time)
        ct = _ensure_utc(c.close_time)
        if ct < ot:
            raise IFIException(
                status_code=400,
                error_code="INVALID_CANDLE_TIMESTAMPS",
                message=f"Candle close_time {ct.isoformat()} precedes open_time {ot.isoformat()} for {c.symbol}.",
            )
        if ot < start_utc or ct > end_utc:
            continue
        key = (c.symbol, ot)
        if key in seen_candle_keys:
            dup_candles += 1
            continue
        seen_candle_keys.add(key)
        if c.symbol in prev_ts_by_sym and ot < prev_ts_by_sym[c.symbol]:
            out_of_order = True
        prev_ts_by_sym[c.symbol] = ot
        candles_by_sym[c.symbol].append(c)

    if dup_candles > 0:
        warnings.append(f"Removed {dup_candles} duplicate candle(s).")
    if out_of_order:
        warnings.append("Corrected out-of-order candle timestamps by sorting chronologically.")

    for sym in candles_by_sym:
        candles_by_sym[sym].sort(key=lambda x: _ensure_utc(x.open_time))

    # Staleness check against latest available candle
    latest_close = max(
        (_ensure_utc(c.close_time) for sym_list in candles_by_sym.values() for c in sym_list),
        default=None,
    )
    if latest_close is not None and max_staleness_seconds is not None:
        now = _ensure_utc(reference_now or datetime.now(timezone.utc))
        age_sec = max(0.0, (now - latest_close).total_seconds())
        if age_sec > max_staleness_seconds:
            msg = f"Historical dataset is stale ({age_sec:.1f}s > {max_staleness_seconds:.1f}s)."
            if not allow_qualified_run:
                raise IFIException(status_code=422, error_code="STALE_HISTORICAL_DATA", message=msg)
            warnings.append(msg)

    # Coverage calculation
    step = _timeframe_delta(timeframe)
    expected_bars = max(1, int((end_utc - start_utc) / step))
    actual_bars = sum(len(v) for v in candles_by_sym.values())
    total_expected = expected_bars * max(1, len(symbols))
    coverage_pct = min(100.0, round((actual_bars / total_expected) * 100.0, 2))
    if coverage_pct < 80.0:
        msg = f"Incomplete historical candle coverage ({coverage_pct:.2f}%)."
        if not allow_qualified_run:
            raise IFIException(status_code=422, error_code="INSUFFICIENT_DATA_COVERAGE", message=msg)
        warnings.append(msg)

    # Validate and deduplicate signals
    signals_by_sym: dict[str, list[HistoricalSignalInput]] = {s: [] for s in symbols}
    seen_sig_keys: set[tuple[str, datetime, str]] = set()
    for s in signals:
        if s.symbol not in signals_by_sym:
            continue
        st = _ensure_utc(s.signal_timestamp)
        if st < start_utc or st > end_utc:
            continue
        skey = (s.symbol, st, s.direction.value)
        if skey in seen_sig_keys:
            dup_signals += 1
            continue
        seen_sig_keys.add(skey)
        signals_by_sym[s.symbol].append(s)

    if dup_signals > 0:
        warnings.append(f"Removed {dup_signals} duplicate signal(s).")
    for sym in signals_by_sym:
        signals_by_sym[sym].sort(key=lambda x: _ensure_utc(x.signal_timestamp))

    return ValidatedHistoricalDataset(
        candles_by_symbol=candles_by_sym,
        signals_by_symbol=signals_by_sym,
        data_coverage_pct=coverage_pct,
        warnings=warnings,
        duplicate_candles_removed=dup_candles,
        duplicate_signals_removed=dup_signals,
        out_of_order_corrected=out_of_order,
    )
