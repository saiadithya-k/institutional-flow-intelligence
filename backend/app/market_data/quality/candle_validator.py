"""OHLCV candle validation, timeframe alignment, duplicate detection, and gap classification."""

from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import math

from app.market_data.quality.enums import (
    GapClassification,
    MarketSessionState,
    QualityReasonCode,
)
from app.market_data.quality.schemas import (
    CandleGapRecord,
    NormalizedCandleObservation,
)
from app.market_data.quality.session_validator import IndianMarketSessionValidator

_TIMEFRAME_MINUTES: dict[str, int] = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "2h": 120,
    "4h": 240,
}


@dataclass
class CandleValidationReport:
    """Structured OHLCV validation result."""

    hard_failure: bool = False
    is_duplicate: bool = False
    score: float = 100.0
    reason_codes: list[QualityReasonCode] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class CandleValidator:
    """Validates OHLCV consistency, timeframe alignment, duplicates, and gaps."""

    def __init__(self, *, max_seen_candles: int = 50_000) -> None:
        self.max_seen_candles = max_seen_candles
        self._seen: OrderedDict[str, bool] = OrderedDict()

    @staticmethod
    def is_timestamp_aligned(open_time_utc: datetime, timeframe: str) -> bool:
        """Verify candle open timestamp aligns with minute/hour timeframe boundaries."""
        tf = timeframe.strip().lower()
        if tf in ("1d", "1w", "1mo"):
            return True
        mins = _TIMEFRAME_MINUTES.get(tf)
        if mins is None:
            return True
        if open_time_utc.second != 0 or open_time_utc.microsecond != 0:
            return False
        total_minutes = open_time_utc.hour * 60 + open_time_utc.minute
        return (total_minutes % mins) == 0

    def validate(self, candle: NormalizedCandleObservation) -> CandleValidationReport:
        """Validate a single OHLCV candle without repairing or fabricating values."""
        report = CandleValidationReport()

        o, h, l, c = float(candle.open), float(candle.high), float(candle.low), float(candle.close)
        if not all(math.isfinite(x) for x in (o, h, l, c)) or min(o, h, l, c) <= 0:
            report.hard_failure = True
            report.reason_codes.append(QualityReasonCode.INVALID_OHLC)
            report.warnings.append("Non-finite or non-positive OHLC price.")
            report.score = 0.0
            return report

        if h < l or h < max(o, c) or l > min(o, c):
            report.hard_failure = True
            report.reason_codes.append(QualityReasonCode.INVALID_OHLC)
            report.warnings.append("Inconsistent OHLC bounds (H < L or H/L outside O/C).")
            report.score = 0.0
            return report

        if candle.volume < 0:
            report.hard_failure = True
            report.reason_codes.append(QualityReasonCode.NEGATIVE_VOLUME)
            report.warnings.append(f"Negative candle volume: {candle.volume}.")
            report.score = 0.0
            return report

        if not self.is_timestamp_aligned(candle.open_time_utc, candle.timeframe):
            report.hard_failure = True
            report.reason_codes.append(QualityReasonCode.MISALIGNED_CANDLE_TIMESTAMP)
            report.warnings.append(
                f"Candle timestamp {candle.open_time_utc.isoformat()} misaligned for '{candle.timeframe}'."
            )
            report.score = 20.0
            return report

        dedup_key = (
            f"{candle.provider_code}|{candle.provider_instrument_key}|"
            f"{candle.timeframe}|{candle.open_time_utc.isoformat()}"
        )
        if dedup_key in self._seen:
            report.is_duplicate = True
            report.reason_codes.append(QualityReasonCode.DUPLICATE_CANDLE)
            report.warnings.append("Duplicate candle observation detected.")
            report.score = 40.0
            self._seen.move_to_end(dedup_key)
            return report

        self._seen[dedup_key] = True
        if len(self._seen) > self.max_seen_candles:
            self._seen.popitem(last=False)
        return report

    @staticmethod
    def detect_gaps(
        candles: list[NormalizedCandleObservation],
        *,
        session_validator: IndianMarketSessionValidator | None = None,
        ingestion_failed: bool = False,
    ) -> list[CandleGapRecord]:
        """Identify and classify missing intervals between ordered candles without filling them."""
        if len(candles) < 2:
            return []
        ordered = sorted(candles, key=lambda x: x.open_time_utc)
        tf = ordered[0].timeframe.strip().lower()
        step_minutes = _TIMEFRAME_MINUTES.get(tf)
        if step_minutes is None:
            step = timedelta(days=1) if tf == "1d" else None
        else:
            step = timedelta(minutes=step_minutes)
        if step is None:
            return []

        gaps: list[CandleGapRecord] = []
        sv = session_validator or IndianMarketSessionValidator()
        for prev_c, next_c in zip(ordered, ordered[1:]):
            cursor = prev_c.open_time_utc + step
            while cursor < next_c.open_time_utc:
                ts_utc = cursor if cursor.tzinfo else cursor.replace(tzinfo=timezone.utc)
                sess_state, sess_reason = sv.get_session_state(
                    segment=prev_c.segment,
                    timestamp_utc=ts_utc,
                )
                if ingestion_failed:
                    g_class = GapClassification.INGESTION_FAILURE
                elif sess_state == MarketSessionState.HOLIDAY:
                    g_class = GapClassification.MARKET_HOLIDAY
                elif sess_state == MarketSessionState.CLOSED:
                    g_class = GapClassification.SESSION_BREAK
                elif prev_c.volume == 0:
                    g_class = GapClassification.NO_TRADE_INTERVAL
                else:
                    g_class = GapClassification.MISSING_OBSERVATION
                gaps.append(
                    CandleGapRecord(
                        instrument_key=prev_c.provider_instrument_key,
                        timeframe=prev_c.timeframe,
                        expected_open_utc=ts_utc,
                        classification=g_class,
                        reason=sess_reason,
                    )
                )
                cursor += step
        return gaps
