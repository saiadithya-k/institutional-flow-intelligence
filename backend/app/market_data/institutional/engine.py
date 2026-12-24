"""Deterministic InstitutionalActivityEngine with deduplicated candidate lifecycle."""

from datetime import datetime, timedelta, timezone
import time

from app.market_data.flow.enums import AggregateStatus
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow.schemas import TradeFlowClassificationResult
from app.market_data.institutional.accumulation_distribution import (
    detect_accumulation_distribution,
)
from app.market_data.institutional.confidence import compute_detection_confidence
from app.market_data.institutional.enums import (
    AccumulationPattern,
    CandidateLifecycleStatus,
    CandidateType,
    DetectionConfidenceCategory,
    DetectionDirection,
    DetectorStatus,
)
from app.market_data.institutional.large_trade import detect_large_trades
from app.market_data.institutional.price_flow_divergence import (
    detect_price_flow_divergence,
)
from app.market_data.institutional.repeated_activity import detect_repeated_activity
from app.market_data.institutional.schemas import (
    CandidateHistoryEntry,
    DetectionInputContract,
    DetectorEvidenceRecord,
    InstitutionalActivityCandidateSchema,
    InstitutionalDetectionMetrics,
)
from app.market_data.institutional.sustained_flow import detect_sustained_flow
from app.market_data.institutional.value_anomaly import detect_value_anomaly
from app.market_data.institutional.volume_anomaly import detect_volume_anomaly

# Latest status changes kept per candidate. The database keeps all of them.
MAX_HISTORY_ENTRIES = 100


class InstitutionalActivityEngine:
    """Runs all 7 deterministic detectors and manages candidate lifecycle state."""

    def __init__(self, *, inactivity_expiry_seconds: int = 3600) -> None:
        self.inactivity_expiry_seconds = inactivity_expiry_seconds
        self._candidates: dict[str, InstitutionalActivityCandidateSchema] = {}
        self.metrics = InstitutionalDetectionMetrics()
        self._total_latency_ms: float = 0.0

    def evaluate(
        self,
        *,
        current: DetectionInputContract,
        historical_windows: list[DetectionInputContract],
        recent_trades: list[TradeFlowClassificationResult] | None = None,
        baseline_trades: list[TradeFlowClassificationResult] | None = None,
    ) -> tuple[InstitutionalActivityCandidateSchema | None, list[DetectorEvidenceRecord]]:
        """Evaluate an eligible M2.3.2 aggregate and return (candidate_or_None, evidence_list)."""
        t0 = time.perf_counter()
        cap = get_provider_trade_capability(current.provider_code)
        if cap is not None and not cap.trade_level_supported:
            self.metrics.provider_exclusions += 1
            return None, []

        if current.aggregate_status in (AggregateStatus.INVALID, AggregateStatus.REBUILDING):
            self.metrics.insufficient_data_count += 1
            return None, []

        evidence: list[DetectorEvidenceRecord] = []
        ev_vol = detect_volume_anomaly(current, historical_windows)
        ev_val = detect_value_anomaly(current, historical_windows)
        evidence.extend([ev_vol, ev_val])

        seq_windows = [
            w
            for w in historical_windows
            if w.provider_instrument_key == current.provider_instrument_key
            and w.timeframe == current.timeframe
            and w.window_end <= current.window_start
        ] + [current]
        ev_sust = detect_sustained_flow(seq_windows)
        evidence.append(ev_sust)

        if recent_trades:
            ev_large = detect_large_trades(
                recent_trades,
                baseline_trades or [],
            )
            ev_rep = detect_repeated_activity(recent_trades)
            evidence.extend([ev_large, ev_rep])

        ev_div = detect_price_flow_divergence(current)
        evidence.append(ev_div)

        pattern, ev_accum = detect_accumulation_distribution(current, evidence)
        evidence.append(ev_accum)

        self.metrics.detector_executions += len(evidence)
        self.metrics.insufficient_data_count += sum(
            1 for e in evidence if e.status == DetectorStatus.INSUFFICIENT_DATA
        )

        unk_ratio = float(current.unknown_ratio) if current.unknown_ratio is not None else 0.0
        conf_score, conf_cat, ind_cats = compute_detection_confidence(
            evidence,
            classification_coverage=current.classification_coverage,
            unknown_ratio=unk_ratio,
        )

        triggered = [e for e in evidence if e.status == DetectorStatus.TRIGGERED]
        candidate: InstitutionalActivityCandidateSchema | None = None

        if triggered and conf_cat != DetectionConfidenceCategory.INSUFFICIENT:
            if pattern == AccumulationPattern.POSSIBLE_ACCUMULATION:
                c_type = CandidateType.POSSIBLE_ACCUMULATION
                direction = DetectionDirection.BUY_SIDE
            elif pattern == AccumulationPattern.POSSIBLE_DISTRIBUTION:
                c_type = CandidateType.POSSIBLE_DISTRIBUTION
                direction = DetectionDirection.SELL_SIDE
            else:
                c_type = CandidateType.INSTITUTIONAL_ACTIVITY_CANDIDATE
                buy_cnt = sum(1 for e in triggered if e.direction == DetectionDirection.BUY_SIDE)
                sell_cnt = sum(1 for e in triggered if e.direction == DetectionDirection.SELL_SIDE)
                direction = (
                    DetectionDirection.BUY_SIDE
                    if buy_cnt > sell_cnt
                    else (DetectionDirection.SELL_SIDE if sell_cnt > buy_cnt else DetectionDirection.NEUTRAL)
                )

            c_key = f"{current.provider_code}|{current.provider_instrument_key}|{current.timeframe}|{c_type.value}|{direction.value}"
            now = current.window_end
            existing = self._candidates.get(c_key)

            if existing is None or existing.lifecycle_status in (
                CandidateLifecycleStatus.RESOLVED,
                CandidateLifecycleStatus.INVALIDATED,
            ):
                candidate = InstitutionalActivityCandidateSchema(
                    candidate_key=c_key,
                    provider_code=current.provider_code,
                    instrument_id=current.instrument_id,
                    provider_instrument_key=current.provider_instrument_key,
                    market=current.market,
                    timeframe=current.timeframe,
                    candidate_type=c_type,
                    direction=direction,
                    lifecycle_status=CandidateLifecycleStatus.DETECTED,
                    confidence_score=conf_score,
                    confidence_category=conf_cat,
                    first_detected_at=now,
                    last_updated_at=now,
                    source_watermark=current.source_watermark,
                    evidence_categories=ind_cats,
                    evidence_records=evidence,
                    history=[
                        CandidateHistoryEntry(
                            timestamp=now,
                            previous_status=None,
                            new_status=CandidateLifecycleStatus.DETECTED,
                            confidence_score=conf_score,
                            reason="Initial candidate detected.",
                        )
                    ],
                    data_classification=current.data_classification,
                    entitlement_reference=current.entitlement_reference,
                )
                self._candidates[c_key] = candidate
                self.metrics.candidates_detected += 1
                self._record_transition(CandidateLifecycleStatus.DETECTED)
            else:
                prev_status = existing.lifecycle_status
                if conf_score > existing.confidence_score + 0.03:
                    new_status = CandidateLifecycleStatus.STRENGTHENING
                    reason = "Confidence strengthened on subsequent window."
                elif conf_score < existing.confidence_score - 0.03:
                    new_status = CandidateLifecycleStatus.WEAKENING
                    reason = "Confidence weakened on subsequent window."
                else:
                    new_status = CandidateLifecycleStatus.ACTIVE
                    reason = "Candidate sustained across subsequent window."

                existing.lifecycle_status = new_status
                existing.confidence_score = conf_score
                existing.confidence_category = conf_cat
                existing.last_updated_at = now
                existing.source_watermark = current.source_watermark
                existing.evidence_categories = ind_cats
                existing.evidence_records = evidence
                existing.history.append(
                    CandidateHistoryEntry(
                        timestamp=now,
                        previous_status=prev_status,
                        new_status=new_status,
                        confidence_score=conf_score,
                        reason=reason,
                    )
                )
                del existing.history[:-MAX_HISTORY_ENTRIES]
                candidate = existing
                self.metrics.candidates_updated += 1
                self._record_transition(new_status)

            ck = conf_cat.value
            self.metrics.confidence_distribution[ck] = (
                self.metrics.confidence_distribution.get(ck, 0) + 1
            )

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self._total_latency_ms += elapsed_ms
        execs = max(1, self.metrics.detector_executions)
        self.metrics.average_detection_latency_ms = round(self._total_latency_ms / execs, 4)
        return candidate, evidence

    def _record_transition(self, status: CandidateLifecycleStatus) -> None:
        key = status.value
        self.metrics.lifecycle_transitions[key] = (
            self.metrics.lifecycle_transitions.get(key, 0) + 1
        )

    def resolve_candidate(
        self, candidate_key: str, *, reason: str = "Pattern resolved."
    ) -> InstitutionalActivityCandidateSchema | None:
        cand = self._candidates.get(candidate_key)
        if cand is None:
            return None
        prev = cand.lifecycle_status
        cand.lifecycle_status = CandidateLifecycleStatus.RESOLVED
        cand.last_updated_at = datetime.now(timezone.utc)
        cand.history.append(
            CandidateHistoryEntry(
                previous_status=prev,
                new_status=CandidateLifecycleStatus.RESOLVED,
                confidence_score=cand.confidence_score,
                reason=reason,
            )
        )
        self.metrics.candidates_resolved += 1
        self._record_transition(CandidateLifecycleStatus.RESOLVED)
        return cand

    def invalidate_candidate(
        self, candidate_key: str, *, reason: str = "Underlying evidence invalidated."
    ) -> InstitutionalActivityCandidateSchema | None:
        cand = self._candidates.get(candidate_key)
        if cand is None:
            return None
        prev = cand.lifecycle_status
        cand.lifecycle_status = CandidateLifecycleStatus.INVALIDATED
        cand.confidence_score = 0.0
        cand.confidence_category = DetectionConfidenceCategory.INSUFFICIENT
        cand.last_updated_at = datetime.now(timezone.utc)
        cand.history.append(
            CandidateHistoryEntry(
                previous_status=prev,
                new_status=CandidateLifecycleStatus.INVALIDATED,
                confidence_score=0.0,
                reason=reason,
            )
        )
        self.metrics.candidates_invalidated += 1
        self._record_transition(CandidateLifecycleStatus.INVALIDATED)
        return cand

    def expire_inactive(self, *, now: datetime | None = None) -> list[InstitutionalActivityCandidateSchema]:
        """Resolve active candidates that have exceeded the inactivity expiry window."""
        current = now or datetime.now(timezone.utc)
        cutoff = current - timedelta(seconds=self.inactivity_expiry_seconds)
        expired: list[InstitutionalActivityCandidateSchema] = []
        for k, cand in self._candidates.items():
            if cand.lifecycle_status in (
                CandidateLifecycleStatus.DETECTED,
                CandidateLifecycleStatus.ACTIVE,
                CandidateLifecycleStatus.STRENGTHENING,
                CandidateLifecycleStatus.WEAKENING,
            ) and cand.last_updated_at < cutoff:
                self.resolve_candidate(k, reason="Expired after inactivity period.")
                expired.append(cand)
        return expired

    def restore(self, candidate: InstitutionalActivityCandidateSchema) -> None:
        self._candidates[candidate.candidate_key] = candidate

    def list_candidates(self) -> list[InstitutionalActivityCandidateSchema]:
        return list(self._candidates.values())

    def get_candidate(self, candidate_id: str) -> InstitutionalActivityCandidateSchema | None:
        for cand in self._candidates.values():
            if str(cand.candidate_id) == candidate_id:
                return cand
        return None
