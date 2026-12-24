"""Provider-independent MarketDataQualityEngine orchestrating all validation dimensions."""

from collections import deque
from datetime import datetime, timedelta, timezone
import math
import time

from app.market_data.quality.candle_validator import CandleValidator
from app.market_data.quality.depth_validator import MAX_DEPTH_QUANTITY, validate_market_depth
from app.market_data.quality.duplicate_detector import DuplicateDetector
from app.market_data.quality.enums import (
    MarketSessionState,
    QualityReasonCode,
    ValidationOutcome,
)
from app.market_data.quality.schemas import (
    NormalizedCandleObservation,
    NormalizedQuoteObservation,
    QualityDimensionScores,
    QualityOverviewMetrics,
    QualityValidationResult,
    RejectionDiagnostic,
)
from app.market_data.quality.scoring import compute_quality_score
from app.market_data.quality.sequence_tracker import SequenceTracker
from app.market_data.quality.session_validator import IndianMarketSessionValidator
from app.market_data.quality.staleness_monitor import StalenessMonitor


class MarketDataQualityEngine:
    """Centralized, bounded quality-monitoring and validation engine."""

    def __init__(
        self,
        *,
        duplicate_detector: DuplicateDetector | None = None,
        sequence_tracker: SequenceTracker | None = None,
        staleness_monitor: StalenessMonitor | None = None,
        session_validator: IndianMarketSessionValidator | None = None,
        candle_validator: CandleValidator | None = None,
        max_rejection_history: int = 500,
        future_timestamp_skew_seconds: float = 5.0,
    ) -> None:
        self.duplicate_detector = (
            duplicate_detector if duplicate_detector is not None else DuplicateDetector()
        )
        self.sequence_tracker = sequence_tracker or SequenceTracker()
        self.staleness_monitor = staleness_monitor or StalenessMonitor()
        self.session_validator = session_validator or IndianMarketSessionValidator()
        self.candle_validator = candle_validator or CandleValidator()
        self.future_timestamp_skew_seconds = future_timestamp_skew_seconds

        self._metrics = QualityOverviewMetrics()
        self._rejections: deque[RejectionDiagnostic] = deque(maxlen=max_rejection_history)
        self._total_latency_ms: float = 0.0
        self._provider_scores: dict[str, list[float]] = {}
        self._instrument_scores: dict[str, list[float]] = {}

    def _record_metrics(self, result: QualityValidationResult, elapsed_ms: float) -> None:
        self._metrics.total_received += 1
        self._total_latency_ms += elapsed_ms
        self._metrics.average_validation_latency_ms = round(
            self._total_latency_ms / self._metrics.total_received, 3
        )
        self._metrics.feed_interruptions = self.staleness_monitor.feed_interruptions

        if result.outcome == ValidationOutcome.ACCEPTED:
            self._metrics.accepted += 1
        elif result.outcome == ValidationOutcome.ACCEPTED_WITH_WARNINGS:
            self._metrics.accepted_with_warnings += 1
        elif result.outcome == ValidationOutcome.REJECTED:
            self._metrics.rejected += 1
        elif result.outcome == ValidationOutcome.DUPLICATE:
            self._metrics.duplicate += 1
        elif result.outcome == ValidationOutcome.OUT_OF_ORDER:
            self._metrics.out_of_order += 1
        elif result.outcome == ValidationOutcome.STALE:
            self._metrics.stale_observations += 1

        if result.outcome not in (ValidationOutcome.ACCEPTED, ValidationOutcome.ACCEPTED_WITH_WARNINGS):
            for rc in result.reason_codes:
                key = rc.value
                self._metrics.top_rejection_reasons[key] = (
                    self._metrics.top_rejection_reasons.get(key, 0) + 1
                )
            self._rejections.append(
                RejectionDiagnostic(
                    observation_id=result.observation_id,
                    provider_code=result.provider_code,
                    provider_instrument_key=result.provider_instrument_key,
                    outcome=result.outcome,
                    reason_codes=result.reason_codes,
                    quality_score=result.quality_score,
                    warnings=result.warnings,
                    validation_timestamp=result.validation_timestamp,
                )
            )

        p_list = self._provider_scores.setdefault(result.provider_code, [])
        p_list.append(result.quality_score)
        if len(p_list) > 500:
            p_list.pop(0)
        self._metrics.per_provider_scores[result.provider_code] = round(
            sum(p_list) / len(p_list), 2
        )

        i_list = self._instrument_scores.setdefault(result.provider_instrument_key, [])
        i_list.append(result.quality_score)
        if len(i_list) > 500:
            i_list.pop(0)
        self._metrics.per_instrument_scores[result.provider_instrument_key] = round(
            sum(i_list) / len(i_list), 2
        )

        if self._metrics.per_provider_scores:
            self._metrics.overall_quality_score = round(
                sum(self._metrics.per_provider_scores.values())
                / len(self._metrics.per_provider_scores),
                2,
            )

    def validate_quote(
        self,
        obs: NormalizedQuoteObservation,
        *,
        is_reconnect_snapshot: bool = False,
        require_verified_calendar: bool = False,
    ) -> QualityValidationResult:
        """Validate a normalized quote/tick observation across all quality dimensions."""
        t0 = time.perf_counter()
        dims = QualityDimensionScores()
        reasons: list[QualityReasonCode] = []
        warnings: list[str] = []
        hard_failure = False

        # 1. Price validation
        for field_name, val in (
            ("ltp", obs.ltp),
            ("bid_price", obs.bid_price),
            ("ask_price", obs.ask_price),
        ):
            if val is None:
                continue
            fval = float(val)
            if not math.isfinite(fval):
                hard_failure = True
                dims.price_validity = 0.0
                reasons.append(QualityReasonCode.NON_FINITE_PRICE)
                warnings.append(f"{field_name} is non-finite ({val}).")
            elif (field_name == "ltp" and fval <= 0) or (field_name != "ltp" and fval < 0):
                hard_failure = True
                dims.price_validity = 0.0
                reasons.append(QualityReasonCode.INVALID_PRICE)
                warnings.append(f"{field_name} has invalid value ({val}).")

        if obs.bid_price is not None and obs.ask_price is not None and dims.price_validity > 0:
            bp, ap = float(obs.bid_price), float(obs.ask_price)
            if bp > 0 and ap > 0:
                if bp > ap:
                    reasons.append(QualityReasonCode.CROSSED_MARKET)
                    warnings.append(f"Crossed quote: bid {bp} > ask {ap}.")
                    dims.price_validity = min(dims.price_validity, 75.0)
                elif bp == ap:
                    reasons.append(QualityReasonCode.LOCKED_MARKET)
                    warnings.append(f"Locked quote: bid == ask == {bp}.")
                    dims.price_validity = min(dims.price_validity, 90.0)

        # 2. Quantity validation
        for q_name, q_val in (
            ("ltq", obs.ltq),
            ("bid_quantity", obs.bid_quantity),
            ("ask_quantity", obs.ask_quantity),
            ("volume_traded_today", obs.volume_traded_today),
        ):
            if q_val is None:
                continue
            if q_val < 0:
                hard_failure = True
                dims.quantity_validity = 0.0
                reasons.append(QualityReasonCode.NEGATIVE_QUANTITY)
                warnings.append(f"{q_name} is negative ({q_val}).")
            elif q_val > MAX_DEPTH_QUANTITY:
                hard_failure = True
                dims.quantity_validity = 0.0
                reasons.append(QualityReasonCode.QUANTITY_OVERFLOW)
                warnings.append(f"{q_name} exceeds maximum bounds ({q_val}).")

        # 3. Instrument mapping metadata
        if obs.instrument_id is None and not obs.provider_instrument_key.strip():
            hard_failure = True
            dims.instrument_mapping = 0.0
            reasons.append(QualityReasonCode.MISSING_INSTRUMENT_METADATA)
            warnings.append("Missing instrument_id and provider_instrument_key.")
        elif obs.instrument_id is None:
            dims.instrument_mapping = 80.0
            warnings.append("Internal instrument_id not resolved; using provider_instrument_key.")

        # 4. Timestamp validation
        if obs.source_timestamp_utc is None:
            hard_failure = True
            dims.timestamp_validity = 0.0
            reasons.append(QualityReasonCode.MISSING_SOURCE_TIMESTAMP)
            warnings.append("Missing source_timestamp_utc.")
        else:
            src_ts = (
                obs.source_timestamp_utc
                if obs.source_timestamp_utc.tzinfo
                else obs.source_timestamp_utc.replace(tzinfo=timezone.utc)
            )
            recv_ts = (
                obs.received_timestamp
                if obs.received_timestamp.tzinfo
                else obs.received_timestamp.replace(tzinfo=timezone.utc)
            )
            if src_ts > recv_ts + timedelta(seconds=self.future_timestamp_skew_seconds):
                hard_failure = True
                dims.timestamp_validity = 0.0
                reasons.append(QualityReasonCode.FUTURE_TIMESTAMP)
                warnings.append(
                    f"Future source timestamp {src_ts.isoformat()} > received {recv_ts.isoformat()}."
                )

        # 5. Session validation
        session_state = MarketSessionState.UNKNOWN
        if obs.source_timestamp_utc is not None:
            session_state, sess_reason = self.session_validator.get_session_state(
                segment=obs.segment,
                timestamp_utc=obs.source_timestamp_utc,
                require_verified_calendar=require_verified_calendar,
            )
            if session_state == MarketSessionState.UNKNOWN:
                dims.session_consistency = 75.0
                reasons.append(QualityReasonCode.SESSION_UNKNOWN)
                warnings.append(sess_reason)
            elif session_state in (MarketSessionState.CLOSED, MarketSessionState.HOLIDAY):
                dims.session_consistency = 85.0
                reasons.append(QualityReasonCode.MARKET_CLOSED)
                warnings.append(sess_reason)

        # 6. Depth validation
        depth_report = validate_market_depth(obs.depth, feed_mode=obs.feed_mode)
        dims.depth_consistency = depth_report.score
        for rc in depth_report.reason_codes:
            if rc not in reasons:
                reasons.append(rc)
        warnings.extend(depth_report.warnings)
        if depth_report.hard_failure:
            hard_failure = True
            self._metrics.invalid_depth_snapshots += 1

        spread = depth_report.spread
        if spread is None and obs.bid_price is not None and obs.ask_price is not None:
            bp, ap = float(obs.bid_price), float(obs.ask_price)
            if bp > 0 and ap > 0:
                spread = round(ap - bp, 6)

        # 7. Duplicate detection (skip if already hard-failed)
        is_duplicate = False
        if not hard_failure:
            fp = DuplicateDetector.build_fingerprint(
                {
                    "trade": obs.trade_key,
                    "ltp": obs.ltp,
                    "ltq": obs.ltq,
                    "bid": obs.bid_price,
                    "ask": obs.ask_price,
                    "depth_len": len(obs.depth),
                    "vol": obs.volume_traded_today,
                }
            )
            is_duplicate = self.duplicate_detector.check_and_record(
                provider_code=obs.provider_code,
                instrument_key=obs.provider_instrument_key,
                source_timestamp_utc=obs.source_timestamp_utc,
                event_type=obs.event_type,
                sequence_id=obs.sequence_id,
                payload_fingerprint=fp,
                now=obs.received_timestamp,
            )
            if is_duplicate:
                dims.duplicate_rate = 0.0
                reasons.append(QualityReasonCode.DUPLICATE_EVENT)
                warnings.append("Duplicate quote observation detected.")

        # 8. Out-of-order & sequence tracking
        is_out_of_order = False
        if not hard_failure and not is_duplicate:
            seq_reasons = self.sequence_tracker.evaluate(
                provider_code=obs.provider_code,
                instrument_key=obs.provider_instrument_key,
                source_timestamp_utc=obs.source_timestamp_utc,
                sequence_id=obs.sequence_id,
                is_reconnect_snapshot=is_reconnect_snapshot,
            )
            for sr in seq_reasons:
                if sr not in reasons:
                    reasons.append(sr)
            if (
                QualityReasonCode.OUT_OF_ORDER_EVENT in seq_reasons
                or QualityReasonCode.REPLAYED_EVENT in seq_reasons
            ):
                is_out_of_order = True
                dims.sequence_integrity = 20.0
                warnings.append("Out-of-order or replayed observation detected.")
            elif QualityReasonCode.SEQUENCE_GAP in seq_reasons:
                dims.sequence_integrity = 65.0
                warnings.append("Sequence gap detected prior to this observation.")

        # 9. Staleness & freshness monitoring
        is_stale = False
        fresh_reasons = self.staleness_monitor.check_observation_freshness(
            source_timestamp_utc=obs.source_timestamp_utc,
            received_timestamp=obs.received_timestamp,
            session_state=session_state,
            is_low_activity=obs.is_low_activity,
        )
        for fr in fresh_reasons:
            if fr not in reasons:
                reasons.append(fr)
        if QualityReasonCode.STALE_FEED in fresh_reasons or QualityReasonCode.FEED_DISCONNECTED in fresh_reasons:
            is_stale = True
            dims.freshness = 15.0
            warnings.append("Observation flagged as stale or received while feed disconnected.")
        elif QualityReasonCode.MISSING_HEARTBEAT in fresh_reasons:
            dims.freshness = 70.0
            warnings.append("Heartbeat timeout exceeded.")
        elif QualityReasonCode.LOW_ACTIVITY_INSTRUMENT in fresh_reasons:
            dims.freshness = 80.0
            warnings.append("Low-activity instrument update interval exceeded normal threshold.")

        if not hard_failure and not is_duplicate and not is_out_of_order and not is_stale:
            self.staleness_monitor.record_observation(
                provider_code=obs.provider_code,
                instrument_key=obs.provider_instrument_key,
                feed_mode=obs.feed_mode,
                is_quote=True,
                has_depth=bool(obs.depth),
                is_low_activity=obs.is_low_activity,
                received_at=obs.received_timestamp,
            )

        # 10. Determine explicit outcome & compute score
        if hard_failure:
            outcome = ValidationOutcome.REJECTED
        elif is_duplicate:
            outcome = ValidationOutcome.DUPLICATE
        elif is_out_of_order:
            outcome = ValidationOutcome.OUT_OF_ORDER
        elif is_stale:
            outcome = ValidationOutcome.STALE
        elif warnings:
            outcome = ValidationOutcome.ACCEPTED_WITH_WARNINGS
        else:
            outcome = ValidationOutcome.ACCEPTED

        score, band = compute_quality_score(
            dims,
            hard_failure=(outcome in (ValidationOutcome.REJECTED, ValidationOutcome.DUPLICATE, ValidationOutcome.STALE, ValidationOutcome.OUT_OF_ORDER)),
        )
        result = QualityValidationResult(
            observation_id=obs.observation_id,
            provider_code=obs.provider_code,
            instrument_id=obs.instrument_id,
            provider_instrument_key=obs.provider_instrument_key,
            quality_score=score,
            quality_band=band,
            dimension_scores=dims,
            outcome=outcome,
            reason_codes=reasons or [QualityReasonCode.VALID],
            warnings=warnings,
            spread=spread,
            session_state=session_state,
            data_classification=obs.data_classification,
            entitlement_reference=obs.entitlement_reference,
        )
        self._record_metrics(result, (time.perf_counter() - t0) * 1000.0)
        return result

    def validate_candle(self, candle: NormalizedCandleObservation) -> QualityValidationResult:
        """Validate a normalized OHLCV candle observation."""
        t0 = time.perf_counter()
        dims = QualityDimensionScores()
        report = self.candle_validator.validate(candle)
        dims.candle_integrity = report.score
        session_state, _ = self.session_validator.get_session_state(
            segment=candle.segment,
            timestamp_utc=candle.open_time_utc,
        )
        if report.hard_failure:
            outcome = ValidationOutcome.REJECTED
            self._metrics.invalid_candles += 1
        elif report.is_duplicate:
            outcome = ValidationOutcome.DUPLICATE
        elif report.warnings:
            outcome = ValidationOutcome.ACCEPTED_WITH_WARNINGS
        else:
            outcome = ValidationOutcome.ACCEPTED

        score, band = compute_quality_score(
            dims,
            hard_failure=(outcome in (ValidationOutcome.REJECTED, ValidationOutcome.DUPLICATE)),
        )
        result = QualityValidationResult(
            observation_id=candle.observation_id,
            provider_code=candle.provider_code,
            instrument_id=candle.instrument_id,
            provider_instrument_key=candle.provider_instrument_key,
            quality_score=score,
            quality_band=band,
            dimension_scores=dims,
            outcome=outcome,
            reason_codes=report.reason_codes or [QualityReasonCode.VALID],
            warnings=report.warnings,
            session_state=session_state,
            data_classification=candle.data_classification,
            entitlement_reference=candle.entitlement_reference,
        )
        self._record_metrics(result, (time.perf_counter() - t0) * 1000.0)
        return result

    def get_overview(self) -> QualityOverviewMetrics:
        """Return bounded observability metrics snapshot."""
        return self._metrics.model_copy(deep=True)

    def get_rejections(self, *, limit: int = 100) -> list[RejectionDiagnostic]:
        """Return recent bounded rejection/duplicate/stale diagnostics."""
        items = list(self._rejections)
        return list(reversed(items))[:limit]
