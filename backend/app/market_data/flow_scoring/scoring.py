"""Deterministic FlowStrengthScoringEngine for M2.3.4."""

from collections import deque
import time

from app.entitlements.enums import DataClassification
from app.market_data.flow.enums import AggregateStatus
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow_scoring.activity_intensity import (
    classify_activity_intensity_band,
    compute_activity_intensity,
)
from app.market_data.flow_scoring.directional_pressure import (
    classify_strength_band,
    compute_directional_pressures,
)
from app.market_data.flow_scoring.enums import ScoreStatus
from app.market_data.flow_scoring.evidence_confidence import (
    classify_confidence_band,
    compute_evidence_confidence,
)
from app.market_data.flow_scoring.explanations import build_score_explanation
from app.market_data.flow_scoring.normalization import normalize_flow_features
from app.market_data.flow_scoring.schemas import (
    FlowScoringInput,
    FlowStrengthConfig,
    FlowStrengthMetrics,
    FlowStrengthScoreResult,
)
from app.market_data.flow_scoring.stability import ScoreStabilityTracker
from app.market_data.institutional.enums import DetectorStatus
from app.market_data.institutional.schemas import DetectionInputContract

# Results kept per key for the history views.
MAX_HISTORY = 200


class FlowStrengthScoringEngine:
    """Computes independent buying, selling, intensity, confidence, and net bias scores."""

    def __init__(self, config: FlowStrengthConfig | None = None) -> None:
        self.config = config or FlowStrengthConfig()
        self.stability = ScoreStabilityTracker(self.config)
        self._latest_scores: dict[tuple[str, str, str], FlowStrengthScoreResult] = {}
        self._history: dict[tuple[str, str, str], deque[FlowStrengthScoreResult]] = {}
        self.metrics = FlowStrengthMetrics()
        self._total_latency_ms: float = 0.0

    def _determine_status(
        self,
        scoring_input: FlowScoringInput,
        *,
        has_directional_data: bool,
    ) -> tuple[ScoreStatus, list[str]]:
        agg = scoring_input.aggregate
        reasons: list[str] = []

        cap = get_provider_trade_capability(agg.provider_code)
        if cap is not None and not cap.trade_level_supported:
            reasons.append("UNSUPPORTED_TRADE_LEVEL_CAPABILITY")
            return ScoreStatus.UNSUPPORTED_PROVIDER, reasons

        if not scoring_input.instrument_mapped:
            reasons.append("UNMAPPED_INSTRUMENT")
        if not scoring_input.session_valid:
            reasons.append("INVALID_MARKET_SESSION")
        if scoring_input.has_quality_failure:
            reasons.append("QUALITY_FAILURE")
        if agg.aggregate_status == AggregateStatus.INVALID:
            reasons.append("INVALID_AGGREGATE")
        if reasons:
            return ScoreStatus.INVALID, reasons

        if agg.aggregate_status == AggregateStatus.REBUILDING:
            reasons.append("AGGREGATE_REBUILDING")
            return ScoreStatus.REBUILDING, reasons

        if scoring_input.is_stale:
            reasons.append("STALE_OBSERVATION")
            return ScoreStatus.STALE, reasons

        if not has_directional_data:
            reasons.append("INSUFFICIENT_DIRECTIONAL_DATA")
            return ScoreStatus.INSUFFICIENT_DATA, reasons

        if agg.aggregate_status in (AggregateStatus.OPEN, AggregateStatus.PROVISIONAL):
            reasons.append("PROVISIONAL_AGGREGATE")
            return ScoreStatus.PROVISIONAL, reasons

        if agg.classification_coverage < self.config.min_classification_coverage:
            reasons.append("LOW_CLASSIFICATION_COVERAGE")
            return ScoreStatus.INSUFFICIENT_DATA, reasons

        return ScoreStatus.READY, reasons

    def score(
        self,
        *,
        scoring_input: FlowScoringInput,
        historical_windows: list[DetectionInputContract] | None = None,
        is_recalculation: bool = False,
    ) -> FlowStrengthScoreResult:
        t0 = time.perf_counter()
        agg = scoring_input.aggregate
        history = historical_windows or []

        features = normalize_flow_features(
            current=agg,
            historical_windows=history,
            config=self.config,
        )

        has_dir_data = features.directional_volume > 0.0 or any(
            e.status == DetectorStatus.TRIGGERED for e in scoring_input.evidence
        )
        score_status, reason_codes = self._determine_status(
            scoring_input, has_directional_data=has_dir_data
        )

        if score_status in (
            ScoreStatus.INVALID,
            ScoreStatus.UNSUPPORTED_PROVIDER,
            ScoreStatus.REBUILDING,
            ScoreStatus.INSUFFICIENT_DATA,
        ):
            buying, selling, net_bias = 0.0, 0.0, 0.0
            dir_contribs = []
            dir_weights: dict[str, float] = {}
            intensity, unk_disc, unk_share, int_contribs = (
                (0.0, False, None, [])
                if score_status != ScoreStatus.INSUFFICIENT_DATA
                else compute_activity_intensity(
                    features=features,
                    evidence=scoring_input.evidence,
                    config=self.config,
                    unknown_eligible=not scoring_input.has_quality_failure,
                )
            )
        else:
            buying, selling, net_bias, dir_contribs, dir_weights = compute_directional_pressures(
                features=features,
                evidence=scoring_input.evidence,
                config=self.config,
            )
            intensity, unk_disc, unk_share, int_contribs = compute_activity_intensity(
                features=features,
                evidence=scoring_input.evidence,
                config=self.config,
                unknown_eligible=not scoring_input.has_quality_failure,
            )

        conf, coverage, ind_cats, applied_caps, conf_contribs = compute_evidence_confidence(
            scoring_input=scoring_input,
            features=features,
            score_status=score_status,
            config=self.config,
        )

        buying_band = classify_strength_band(buying, self.config)
        selling_band = classify_strength_band(selling, self.config)
        intensity_band = classify_activity_intensity_band(intensity, self.config)
        conf_band = classify_confidence_band(conf, self.config)

        sm_buy, sm_sell, sm_int, prev_bias, bias_change, trend = self.stability.apply(
            provider_code=agg.provider_code,
            instrument_key=agg.provider_instrument_key,
            timeframe=agg.timeframe,
            raw_buying=buying,
            raw_selling=selling,
            raw_intensity=intensity,
            raw_net_bias=net_bias,
            score_status=score_status,
        )

        missing_ev = list(features.missing_features)
        if not scoring_input.evidence:
            missing_ev.append("institutional_evidence")

        explanation = build_score_explanation(
            score_status=score_status,
            buying_strength=buying,
            selling_strength=selling,
            activity_intensity=intensity,
            net_bias=net_bias,
            evidence_confidence=conf,
            buying_band=buying_band,
            selling_band=selling_band,
            intensity_band=intensity_band,
            confidence_band=conf_band,
            reason_codes=reason_codes,
            applied_caps=applied_caps,
            missing_evidence=missing_ev,
            unknown_disclosed=unk_disc,
            unknown_share=unk_share,
        )

        result = FlowStrengthScoreResult(
            provider_code=agg.provider_code,
            instrument_id=agg.instrument_id,
            provider_instrument_key=agg.provider_instrument_key,
            market=agg.market,
            exchange=agg.exchange,
            currency=agg.currency,
            timeframe=agg.timeframe,
            window_start=agg.window_start,
            window_end=agg.window_end,
            buying_strength=buying,
            selling_strength=selling,
            activity_intensity=intensity,
            evidence_confidence=conf,
            net_directional_bias=net_bias,
            data_coverage=coverage,
            buying_band=buying_band,
            selling_band=selling_band,
            activity_intensity_band=intensity_band,
            confidence_band=conf_band,
            score_status=score_status,
            smoothed_buying_strength=sm_buy,
            smoothed_selling_strength=sm_sell,
            smoothed_activity_intensity=sm_int,
            previous_net_bias=prev_bias,
            net_bias_change=bias_change,
            trend_label=trend,
            unknown_volume_disclosed=unk_disc,
            unknown_volume_share=unk_share,
            independent_evidence_categories=ind_cats,
            component_contributions=dir_contribs + int_contribs + conf_contribs,
            normalized_features=features.model_dump(mode="json"),
            component_weights=dir_weights,
            applied_caps=applied_caps,
            missing_evidence=missing_ev,
            reason_codes=reason_codes,
            explanation=explanation,
            source_watermark=agg.source_watermark,
            calculation_version=self.config.calculation_version,
            data_classification=agg.data_classification,
            entitlement_reference=scoring_input.entitlement_reference or agg.entitlement_reference,
            scored_at=scoring_input.scored_at,
        )

        # Update observability & state
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.metrics.scores_calculated += 1
        self._total_latency_ms += elapsed_ms
        self.metrics.avg_calculation_latency_ms = round(
            self._total_latency_ms / self.metrics.scores_calculated, 4
        )
        if score_status == ScoreStatus.INVALID:
            self.metrics.scores_invalidated += 1
        elif score_status == ScoreStatus.INSUFFICIENT_DATA:
            self.metrics.insufficient_data_scores += 1
        elif score_status == ScoreStatus.PROVISIONAL:
            self.metrics.provisional_scores += 1
        elif score_status == ScoreStatus.UNSUPPORTED_PROVIDER:
            self.metrics.provider_capability_exclusions += 1
        if is_recalculation:
            self.metrics.recalculation_count += 1
        self.metrics.missing_feature_counts += len(features.missing_features)
        if agg.data_classification == DataClassification.PERSONAL_RESTRICTED:
            self.metrics.personal_score_counts += 1
        else:
            self.metrics.shared_score_counts += 1

        self.metrics.buying_score_sum += buying
        self.metrics.selling_score_sum += selling
        self.metrics.intensity_score_sum += intensity
        self.metrics.confidence_score_sum += conf

        key = (agg.provider_code, agg.provider_instrument_key, agg.timeframe)
        self._latest_scores[key] = result
        self._add_history(result)
        return result

    def _add_history(self, result: FlowStrengthScoreResult) -> None:
        key = (result.provider_code, result.provider_instrument_key, result.timeframe)
        self._history.setdefault(key, deque(maxlen=MAX_HISTORY)).append(result)

    def restore(self, result: FlowStrengthScoreResult) -> None:
        """Load a saved latest score, including the values later scores are compared with."""
        key = (result.provider_code, result.provider_instrument_key, result.timeframe)
        self._latest_scores[key] = result
        self._add_history(result)
        if result.smoothed_buying_strength is not None:
            self.stability._state[key] = {
                "buying": result.smoothed_buying_strength,
                "selling": result.smoothed_selling_strength or 0.0,
                "intensity": result.smoothed_activity_intensity or 0.0,
                "net_bias": result.net_directional_bias,
            }

    def list_latest_scores(self) -> list[FlowStrengthScoreResult]:
        return list(self._latest_scores.values())

    def get_instrument_scores(self, instrument_key: str) -> list[FlowStrengthScoreResult]:
        return [
            s
            for s in self._latest_scores.values()
            if s.provider_instrument_key == instrument_key
        ]

    def get_instrument_history(
        self, instrument_key: str, *, timeframe: str | None = None
    ) -> list[FlowStrengthScoreResult]:
        items = [
            s
            for (_, instrument, tf), results in self._history.items()
            if instrument == instrument_key and (timeframe is None or tf == timeframe)
            for s in results
        ]
        return sorted(items, key=lambda x: x.window_start)
