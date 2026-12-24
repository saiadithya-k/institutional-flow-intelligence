"""Deterministic MultiTimeframeConfirmationEngine for M2.3.5."""

from collections import deque
from datetime import datetime, timezone
import time

from app.entitlements.enums import DataClassification
from app.market_data.confirmation.agreement import compute_agreement_metrics
from app.market_data.confirmation.alignment import align_timeframe_scores
from app.market_data.confirmation.confidence import compute_confirmation_confidence
from app.market_data.confirmation.conflict import detect_conflicts
from app.market_data.confirmation.direction import classify_timeframe_direction
from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConflictSeverity,
    TimeframeDirection,
    TimeframeEligibility,
    TimeframeGroup,
)
from app.market_data.confirmation.explanations import build_confirmation_explanation
from app.market_data.confirmation.lifecycle import (
    ConfirmationLifecycleState,
    ConfirmationLifecycleTracker,
)
from app.market_data.confirmation.schemas import (
    ConfirmationConfig,
    ConfirmationMetrics,
    MultiTimeframeConfirmationResult,
    TimeframeGroupBias,
    TimeframeScoreEvaluation,
)
from app.market_data.confirmation.timeframe_groups import GROUP_WEIGHTS
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.quality.session_validator import IndianMarketSessionValidator


def _compute_group_bias(
    grp: TimeframeGroup,
    evaluations: list[TimeframeScoreEvaluation],
) -> TimeframeGroupBias:
    grp_all = [e for e in evaluations if e.group == grp]
    eligible = [e for e in grp_all if e.eligibility == TimeframeEligibility.ELIGIBLE]
    if not eligible:
        return TimeframeGroupBias(
            group=grp,
            direction=TimeframeDirection.UNKNOWN,
            confirmation_strength=0.0,
            evidence_confidence=0.0,
            buy_agreement_pct=0.0,
            sell_agreement_pct=0.0,
            eligible_count=0,
            total_in_group=len(grp_all),
            reason_codes=[f"{grp.value}_NO_ELIGIBLE_TIMEFRAMES"],
        )

    buy_cnt = sum(1 for e in eligible if e.direction == TimeframeDirection.BUY)
    sell_cnt = sum(1 for e in eligible if e.direction == TimeframeDirection.SELL)
    conf_cnt = sum(1 for e in eligible if e.direction == TimeframeDirection.CONFLICTED)
    denom = len(eligible)
    buy_pct = round((buy_cnt / denom) * 100.0, 2)
    sell_pct = round((sell_cnt / denom) * 100.0, 2)

    if (buy_cnt > 0 and sell_cnt > 0) or conf_cnt > 0:
        direction = TimeframeDirection.CONFLICTED
        strength = round(
            sum(max(e.buying_strength or 0.0, e.selling_strength or 0.0) for e in eligible) / denom * 0.5,
            2,
        )
    elif buy_cnt > sell_cnt and buy_cnt > 0:
        direction = TimeframeDirection.BUY
        strength = round(sum(e.buying_strength or 0.0 for e in eligible) / denom, 2)
    elif sell_cnt > buy_cnt and sell_cnt > 0:
        direction = TimeframeDirection.SELL
        strength = round(sum(e.selling_strength or 0.0 for e in eligible) / denom, 2)
    else:
        direction = TimeframeDirection.NEUTRAL
        strength = round(
            sum(max(e.buying_strength or 0.0, e.selling_strength or 0.0) for e in eligible) / denom,
            2,
        )

    conf = round(sum(e.evidence_confidence or 0.0 for e in eligible) / denom, 2)
    return TimeframeGroupBias(
        group=grp,
        direction=direction,
        confirmation_strength=strength,
        evidence_confidence=conf,
        buy_agreement_pct=buy_pct,
        sell_agreement_pct=sell_pct,
        eligible_count=denom,
        total_in_group=len(grp_all),
        contributing_score_ids=[str(e.score_id) for e in eligible if e.score_id],
        reason_codes=[f"{grp.value}_{direction.value}"],
    )

# Results kept per key for the history views.
MAX_HISTORY = 200


class MultiTimeframeConfirmationEngine:
    """Evaluates M2.3.4 scores across 1m..1d without duplicating scoring logic."""

    def __init__(
        self,
        config: ConfirmationConfig | None = None,
        session_validator: IndianMarketSessionValidator | None = None,
    ) -> None:
        self.config = config or ConfirmationConfig()
        self.session_validator = session_validator or IndianMarketSessionValidator()
        self.lifecycle = ConfirmationLifecycleTracker(self.config)
        self._latest: dict[tuple[str, str], MultiTimeframeConfirmationResult] = {}
        self._history: dict[tuple[str, str], deque[MultiTimeframeConfirmationResult]] = {}
        self.metrics = ConfirmationMetrics()
        self._total_latency_ms: float = 0.0

    def evaluate(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        market: str,
        exchange: str,
        scores: list[FlowStrengthScoreResult],
        evaluation_cutoff: datetime,
        instrument_id: int | None = None,
        data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
        entitlement_reference: str | None = None,
        previous_scores: dict[str, FlowStrengthScoreResult] | None = None,
    ) -> MultiTimeframeConfirmationResult:
        t0 = time.perf_counter()
        cutoff_utc = (
            evaluation_cutoff
            if evaluation_cutoff.tzinfo is not None
            else evaluation_cutoff.replace(tzinfo=timezone.utc)
        )

        raw_aligned = align_timeframe_scores(
            scores=scores,
            evaluation_cutoff=cutoff_utc,
            config=self.config,
            session_validator=self.session_validator,
            previous_scores=previous_scores,
        )
        evaluations = [classify_timeframe_direction(e, self.config) for e in raw_aligned]

        agr = compute_agreement_metrics(evaluations)
        eligible = [e for e in evaluations if e.eligibility == TimeframeEligibility.ELIGIBLE]
        eligible_cnt = int(agr["eligible_count"])
        buy_cnt = int(agr["buy_count"])
        sell_cnt = int(agr["sell_count"])
        neutral_cnt = int(agr["neutral_count"])
        conflicted_cnt = int(agr["conflicted_count"])
        missing_cnt = int(agr["missing_count"])
        unsupported_cnt = int(agr["unsupported_count"])
        buy_agr_pct = float(agr["buy_agreement_pct"])
        sell_agr_pct = float(agr["sell_agreement_pct"])

        short_bias = _compute_group_bias(TimeframeGroup.SHORT_TERM, evaluations)
        medium_bias = _compute_group_bias(TimeframeGroup.MEDIUM_TERM, evaluations)
        long_bias = _compute_group_bias(TimeframeGroup.LONG_TERM, evaluations)

        conflicts = detect_conflicts(
            evaluations=evaluations,
            short_bias=short_bias,
            medium_bias=medium_bias,
            long_bias=long_bias,
            config=self.config,
        )

        # Separate BUY_CONFIRMATION_STRENGTH and SELL_CONFIRMATION_STRENGTH
        # Using horizon group weights so nested 1m+5m cannot dominate higher timeframes.
        def _side_confirmation_strength(target_dir: TimeframeDirection) -> float:
            if not eligible:
                return 0.0
            active_groups = [
                g
                for g in (short_bias, medium_bias, long_bias)
                if g.eligible_count > 0
            ]
            w_sum = sum(GROUP_WEIGHTS[g.group] for g in active_groups)
            if w_sum <= 0.0:
                return 0.0

            weighted_mag = 0.0
            aligned_groups = 0
            for g in active_groups:
                g_tfs = [e for e in eligible if e.group == g.group]
                if target_dir == TimeframeDirection.BUY:
                    side_vals = [e.buying_strength or 0.0 for e in g_tfs]
                else:
                    side_vals = [e.selling_strength or 0.0 for e in g_tfs]
                g_mag = sum(side_vals) / len(side_vals)
                weighted_mag += g_mag * (GROUP_WEIGHTS[g.group] / w_sum)
                if g.direction == target_dir:
                    aligned_groups += 1

            side_agr = buy_agr_pct if target_dir == TimeframeDirection.BUY else sell_agr_pct
            breadth_score = min(100.0, (eligible_cnt / 4.0) * 100.0)
            horizon_score = min(100.0, (aligned_groups / 3.0) * 100.0)

            raw_s = (
                side_agr * self.config.weight_agreement
                + breadth_score * self.config.weight_breadth
                + weighted_mag * self.config.weight_magnitude
                + horizon_score * (self.config.weight_horizon_alignment + self.config.weight_persistence)
            )
            # Single-timeframe or single-group cap prevents artificial certainty
            if eligible_cnt == 1:
                raw_s = min(raw_s, 45.0)
            elif aligned_groups <= 1 and eligible_cnt < self.config.min_eligible_for_confirmed:
                raw_s = min(raw_s, 58.0)
            return round(max(0.0, min(100.0, raw_s)), 2)

        buy_strength = _side_confirmation_strength(TimeframeDirection.BUY)
        sell_strength = _side_confirmation_strength(TimeframeDirection.SELL)

        # Overall category & direction
        cap = get_provider_trade_capability(provider_code)
        has_severe_conflict = any(c.severity == ConflictSeverity.SEVERE for c in conflicts)
        active_directional_groups_buy = sum(
            1 for g in (short_bias, medium_bias, long_bias) if g.direction == TimeframeDirection.BUY
        )
        active_directional_groups_sell = sum(
            1 for g in (short_bias, medium_bias, long_bias) if g.direction == TimeframeDirection.SELL
        )

        reason_codes: list[str] = []
        if (cap is not None and not cap.trade_level_supported) or unsupported_cnt == len(evaluations):
            category = ConfirmationCategory.UNSUPPORTED_PROVIDER
            overall_dir = TimeframeDirection.UNKNOWN
            overall_strength = 0.0
            reason_codes.append("UNSUPPORTED_PROVIDER_CAPABILITY")
        elif eligible_cnt == 0:
            if any(e.eligibility == TimeframeEligibility.INVALID for e in evaluations):
                category = ConfirmationCategory.INVALID
                reason_codes.append("ALL_TIMEFRAMES_INVALID")
            elif any(e.eligibility == TimeframeEligibility.STALE for e in evaluations):
                category = ConfirmationCategory.STALE
                reason_codes.append("ALL_TIMEFRAMES_STALE")
            else:
                category = ConfirmationCategory.INSUFFICIENT_DATA
                reason_codes.append("INSUFFICIENT_ELIGIBLE_TIMEFRAMES")
            overall_dir = TimeframeDirection.UNKNOWN
            overall_strength = 0.0
        elif has_severe_conflict or (buy_cnt > 0 and sell_cnt > 0) or conflicted_cnt > 0:
            category = ConfirmationCategory.MIXED_OR_CONFLICTED
            overall_dir = TimeframeDirection.CONFLICTED
            overall_strength = round(max(buy_strength, sell_strength) * 0.65, 2)
            reason_codes.append("TIMEFRAME_DIRECTIONAL_CONFLICT")
        elif buy_cnt > 0 and sell_cnt == 0:
            overall_dir = TimeframeDirection.BUY
            overall_strength = buy_strength
            if (
                eligible_cnt >= self.config.min_eligible_for_confirmed
                and active_directional_groups_buy >= self.config.min_groups_for_strong
                and buy_strength >= self.config.strong_confirmation_min_strength
                and buy_agr_pct >= self.config.strong_confirmation_min_agreement
            ):
                category = ConfirmationCategory.STRONG_BUY_CONFIRMATION
            elif (
                eligible_cnt >= 2
                and buy_strength >= self.config.moderate_confirmation_min_strength
            ):
                category = ConfirmationCategory.MODERATE_BUY_CONFIRMATION
            elif buy_strength >= self.config.weak_confirmation_min_strength:
                category = ConfirmationCategory.WEAK_BUY_CONFIRMATION
            else:
                category = ConfirmationCategory.NEUTRAL
        elif sell_cnt > 0 and buy_cnt == 0:
            overall_dir = TimeframeDirection.SELL
            overall_strength = sell_strength
            if (
                eligible_cnt >= self.config.min_eligible_for_confirmed
                and active_directional_groups_sell >= self.config.min_groups_for_strong
                and sell_strength >= self.config.strong_confirmation_min_strength
                and sell_agr_pct >= self.config.strong_confirmation_min_agreement
            ):
                category = ConfirmationCategory.STRONG_SELL_CONFIRMATION
            elif (
                eligible_cnt >= 2
                and sell_strength >= self.config.moderate_confirmation_min_strength
            ):
                category = ConfirmationCategory.MODERATE_SELL_CONFIRMATION
            elif sell_strength >= self.config.weak_confirmation_min_strength:
                category = ConfirmationCategory.WEAK_SELL_CONFIRMATION
            else:
                category = ConfirmationCategory.NEUTRAL
        else:
            category = ConfirmationCategory.NEUTRAL
            overall_dir = TimeframeDirection.NEUTRAL
            overall_strength = round(max(buy_strength, sell_strength), 2)
            reason_codes.append("ALL_ELIGIBLE_NEUTRAL")

        confidence, applied_caps = compute_confirmation_confidence(
            evaluations=evaluations,
            conflicts=conflicts,
            category=category,
            config=self.config,
        )

        lifecycle_key = f"{provider_code}:{instrument_key}"
        (
            lifecycle_status,
            first_at,
            last_at,
            consec_aligned,
            dir_changes,
            str_delta,
            dur_sec,
            lc_history,
            transitioned,
        ) = self.lifecycle.update(
            confirmation_key=lifecycle_key,
            evaluation_cutoff=cutoff_utc,
            direction=overall_dir,
            category=category,
            overall_strength=overall_strength,
            eligible_count=eligible_cnt,
        )

        explanation = build_confirmation_explanation(
            category=category,
            overall_direction=overall_dir,
            buy_strength=buy_strength,
            sell_strength=sell_strength,
            overall_strength=overall_strength,
            confidence=confidence,
            eligible_count=eligible_cnt,
            missing_count=missing_cnt,
            unsupported_count=unsupported_cnt,
            short_bias=short_bias,
            medium_bias=medium_bias,
            long_bias=long_bias,
            conflicts=conflicts,
            applied_caps=applied_caps,
        )

        watermarks = [s.source_watermark for s in scores if s.source_watermark is not None]
        source_watermark = max(watermarks) if watermarks else None

        result = MultiTimeframeConfirmationResult(
            confirmation_key=f"{provider_code}:{instrument_key}:{cutoff_utc.isoformat()}",
            provider_code=provider_code,
            instrument_id=instrument_id,
            provider_instrument_key=instrument_key,
            market=market,
            exchange=exchange,
            evaluation_cutoff=cutoff_utc,
            overall_direction=overall_dir,
            confirmation_category=category,
            buying_confirmation_strength=buy_strength,
            selling_confirmation_strength=sell_strength,
            overall_confirmation_strength=overall_strength,
            evidence_confidence=confidence,
            buy_agreement_pct=buy_agr_pct,
            sell_agreement_pct=sell_agr_pct,
            eligible_timeframe_count=eligible_cnt,
            buy_timeframe_count=buy_cnt,
            sell_timeframe_count=sell_cnt,
            neutral_timeframe_count=neutral_cnt,
            missing_timeframe_count=missing_cnt,
            unsupported_timeframe_count=unsupported_cnt,
            conflicted_timeframe_count=conflicted_cnt,
            short_term_bias=short_bias,
            medium_term_bias=medium_bias,
            long_term_bias=long_bias,
            timeframe_evaluations=evaluations,
            conflicts=conflicts,
            lifecycle_status=lifecycle_status,
            first_detected_at=first_at,
            last_updated_at=last_at,
            consecutive_aligned_evaluations=consec_aligned,
            direction_changes=dir_changes,
            strength_change=str_delta,
            persistence_duration_seconds=dur_sec,
            lifecycle_history=lc_history,
            applied_caps=applied_caps,
            reason_codes=reason_codes,
            explanation=explanation,
            source_watermark=source_watermark,
            calculation_version=self.config.calculation_version,
            data_classification=data_classification,
            entitlement_reference=entitlement_reference,
        )

        # Update observability metrics
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.metrics.confirmations_calculated += 1
        self._total_latency_ms += elapsed_ms
        self.metrics.avg_calculation_latency_ms = round(
            self._total_latency_ms / self.metrics.confirmations_calculated, 4
        )
        self.metrics._strength_sum += overall_strength
        self.metrics._conf_sum += confidence
        self.metrics.avg_confirmation_strength = round(
            self.metrics._strength_sum / self.metrics.confirmations_calculated, 2
        )
        self.metrics.avg_evidence_confidence = round(
            self.metrics._conf_sum / self.metrics.confirmations_calculated, 2
        )
        if category == ConfirmationCategory.STRONG_BUY_CONFIRMATION:
            self.metrics.strong_buying_confirmations += 1
        elif category == ConfirmationCategory.STRONG_SELL_CONFIRMATION:
            self.metrics.strong_selling_confirmations += 1
        elif category == ConfirmationCategory.MIXED_OR_CONFLICTED:
            self.metrics.mixed_conflicted_confirmations += 1
        elif category == ConfirmationCategory.INSUFFICIENT_DATA:
            self.metrics.insufficient_data_confirmations += 1
        elif category == ConfirmationCategory.UNSUPPORTED_PROVIDER:
            self.metrics.provider_capability_exclusions += 1

        self.metrics.missing_timeframe_counts += missing_cnt
        self.metrics.unsupported_timeframe_counts += unsupported_cnt
        self.metrics.stale_score_rejections += sum(
            1 for e in evaluations if e.eligibility == TimeframeEligibility.STALE
        )
        self.metrics.alignment_failures += sum(
            1
            for e in evaluations
            if e.eligibility
            in (
                TimeframeEligibility.FUTURE_LOOKAHEAD,
                TimeframeEligibility.INCOMPATIBLE_WINDOW,
                TimeframeEligibility.SESSION_CLOSED_OR_HOLIDAY,
            )
        )
        if transitioned:
            self.metrics.lifecycle_transitions += 1
        if data_classification == DataClassification.PERSONAL_RESTRICTED:
            self.metrics.personal_confirmation_counts += 1
        else:
            self.metrics.shared_confirmation_counts += 1

        self._latest[(provider_code, instrument_key)] = result
        self._add_history(result)
        return result

    def _add_history(self, result: MultiTimeframeConfirmationResult) -> None:
        key = (result.provider_code, result.provider_instrument_key)
        self._history.setdefault(key, deque(maxlen=MAX_HISTORY)).append(result)

    def restore(self, result: MultiTimeframeConfirmationResult) -> None:
        """Load a saved latest confirmation and its lifecycle."""
        self._latest[(result.provider_code, result.provider_instrument_key)] = result
        self._add_history(result)
        state = ConfirmationLifecycleState(
            first_detected_at=result.first_detected_at,
            last_updated_at=result.last_updated_at,
            direction=result.overall_direction,
            strength=result.overall_confirmation_strength,
            status=result.lifecycle_status,
        )
        state.consecutive_aligned_evaluations = result.consecutive_aligned_evaluations
        state.direction_changes = result.direction_changes
        state.history = list(result.lifecycle_history)
        self.lifecycle._states[f"{result.provider_code}:{result.provider_instrument_key}"] = state

    def list_latest(self) -> list[MultiTimeframeConfirmationResult]:
        return list(self._latest.values())

    def get_instrument_latest(self, instrument_key: str) -> list[MultiTimeframeConfirmationResult]:
        return [
            r
            for r in self._latest.values()
            if r.provider_instrument_key == instrument_key
        ]

    def get_instrument_history(self, instrument_key: str) -> list[MultiTimeframeConfirmationResult]:
        items = [r for (_, key), results in self._history.items() if key == instrument_key for r in results]
        return sorted(items, key=lambda x: x.evaluation_cutoff)
