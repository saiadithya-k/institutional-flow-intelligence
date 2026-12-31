"""SignalValidationEngine consuming existing M2.3.3/M2.3.4/M2.3.5 outputs without altering scores."""

from datetime import datetime, timezone
from typing import Any

from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.market_data.confirmation.enums import TimeframeEligibility
from app.market_data.confirmation.schemas import MultiTimeframeConfirmationResult
from app.market_data.confirmation.service import MultiTimeframeConfirmationService
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow_scoring.enums import ScoreStatus
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.flow_scoring.service import FlowStrengthScoringService
from app.market_data.institutional.enums import CandidateLifecycleStatus, DetectorStatus
from app.market_data.institutional.schemas import InstitutionalActivityCandidateSchema
from app.market_data.institutional.service import InstitutionalActivityService
from app.surveillance.enums import ProvenanceKind, SurveillanceDirection
from app.surveillance.evidence import build_evidence_detail, stale_after_seconds
from app.surveillance.instrument_keys import key_matches
from app.surveillance.schemas import (
    DetectorContributionItem,
    EvidenceDetail,
    ProvenancePayload,
    TimeframeConfirmationItem,
    ValidatedStockSignal,
)


def _infer_symbol_and_exchange(instrument_key: str, market: str, explicit_exchange: str | None = None) -> tuple[str, str]:
    if ":" in instrument_key:
        ex, sym = instrument_key.split(":", 1)
        return sym.strip().upper(), (explicit_exchange or ex).strip().upper()
    default_ex = "NSE" if market == "INDIA" else ("BINANCE" if market == "CRYPTO" else "NASDAQ")
    return instrument_key.strip().upper(), (explicit_exchange or default_ex).strip().upper()


def _map_direction(raw: str | None) -> SurveillanceDirection:
    if not raw:
        return SurveillanceDirection.UNKNOWN
    upper = raw.strip().upper()
    if upper in ("BUY", "BUY_SIDE"):
        return SurveillanceDirection.BUY
    if upper in ("SELL", "SELL_SIDE"):
        return SurveillanceDirection.SELL
    if upper == "NEUTRAL":
        return SurveillanceDirection.NEUTRAL
    return SurveillanceDirection.UNKNOWN


class SignalValidationEngine:
    """Validates stock-level surveillance evidence using read-only existing IFI engines."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        institutional_service: InstitutionalActivityService | None = None,
        flow_strength_service: FlowStrengthScoringService | None = None,
        confirmation_service: MultiTimeframeConfirmationService | None = None,
        delayed_threshold_seconds: int = 900,
    ) -> None:
        self.policy_service = policy_service
        self.institutional_service = institutional_service
        self.flow_strength_service = flow_strength_service
        self.confirmation_service = confirmation_service
        self.delayed_threshold_seconds = delayed_threshold_seconds

    def validate_instrument(
        self,
        *,
        instrument_key: str,
        requested_scope: DataAccessScope,
        watchlist_priority: bool = False,
        previous_activity_score: float | None = None,
        previous_persistence: int = 0,
        previous_as_of: datetime | None = None,
        previous_direction: SurveillanceDirection | None = None,
        symbol_override: str | None = None,
        exchange_override: str | None = None,
        market_override: str | None = None,
        now_ts: datetime | None = None,
    ) -> ValidatedStockSignal:
        """Assemble validated scores & explainability without mutating any M2.3 formula."""
        now = now_ts or datetime.now(timezone.utc)

        candidates = self._matching_candidates(instrument_key, requested_scope)
        scores = self._matching_scores(instrument_key, requested_scope)
        confirmations = self._matching_confirmations(instrument_key, requested_scope)

        provider_code = self._resolve_provider(candidates, scores, confirmations)
        market = market_override or self._resolve_market(candidates, scores, confirmations)
        symbol, exchange = _infer_symbol_and_exchange(
            instrument_key,
            market,
            explicit_exchange=exchange_override or (confirmations[0].exchange if confirmations else None),
        )
        if symbol_override:
            symbol = symbol_override.strip().upper()

        data_cls = self._resolve_classification(candidates, scores, confirmations)
        is_personal = (
            requested_scope == DataAccessScope.PERSONAL
            or data_cls == DataClassification.PERSONAL_RESTRICTED
        )

        # Fail-closed entitlement check when a concrete provider is identified
        coverage_status = "AVAILABLE"
        if provider_code != "UNKNOWN":
            try:
                enforce_shared_pipeline_access(
                    self.policy_service,
                    provider_code,
                    purposes=[DataPurpose.ANALYTICS],
                    target_scope=requested_scope,
                    target_is_shared_pipeline=not is_personal,
                )
            except Exception:
                coverage_status = "ENTITLEMENT_RESTRICTED"
                return self._unavailable_signal(
                    instrument_key=instrument_key,
                    symbol=symbol,
                    exchange=exchange,
                    market=market,
                    provider_code=provider_code,
                    watchlist_priority=watchlist_priority,
                    coverage_status=coverage_status,
                    note="Provider access blocked by fail-closed entitlement policy.",
                    now=now,
                )

        if not candidates and not scores and not confirmations:
            return self._unavailable_signal(
                instrument_key=instrument_key,
                symbol=symbol,
                exchange=exchange,
                market=market,
                provider_code=provider_code,
                watchlist_priority=watchlist_priority,
                coverage_status="NO_EVIDENCE",
                note="No recent detector candidates, flow scores, or confirmations available.",
                now=now,
            )

        best_score = self._pick_best_score(scores, now)
        if best_score is not None:
            # An old detector result must not support a current score.
            candidates = [
                c
                for c in candidates
                if c.source_watermark is None
                or (now - c.source_watermark).total_seconds() <= stale_after_seconds(c.timeframe)
            ]
        buying_score = round(best_score.buying_strength, 2) if best_score else 0.0
        selling_score = round(best_score.selling_strength, 2) if best_score else 0.0
        activity_intensity = round(best_score.activity_intensity, 2) if best_score else 0.0
        evidence_confidence = round(best_score.evidence_confidence, 2) if best_score else 0.0

        detector_items = self._build_detector_contributions(candidates)
        tf_items = self._build_timeframe_confirmations(confirmations, scores)
        confirmed_tfs = sum(1 for item in tf_items if item.confirmed)

        # Preserve explicit BUY / SELL / UNKNOWN directional semantics
        direction = self._resolve_direction(best_score, candidates, confirmations)
        activity_score = (
            buying_score
            if direction == SurveillanceDirection.BUY
            else (selling_score if direction == SurveillanceDirection.SELL else max(buying_score, selling_score))
        )

        # If no M2.3.4 score exists yet, fallback cleanly to detector confidence (0-100 scale) without inventing scores
        if best_score is None and candidates:
            max_cand_conf = max(c.confidence_score for c in candidates)
            evidence_confidence = round(max_cand_conf * 100.0 if max_cand_conf <= 1.0 else max_cand_conf, 2)
            activity_score = evidence_confidence
            if direction == SurveillanceDirection.BUY:
                buying_score = activity_score
            elif direction == SurveillanceDirection.SELL:
                selling_score = activity_score

        provenance = self._build_provenance(
            provider_code=provider_code,
            data_cls=data_cls,
            best_score=best_score,
            candidates=candidates,
            now=now,
        )

        as_of = provenance.source_watermark
        active_persistence = self._count_persistent_windows(
            best_score=best_score,
            direction=direction,
            activity_score=activity_score,
            confirmations=confirmations,
            as_of=as_of,
            previous_persistence=previous_persistence,
            previous_as_of=previous_as_of,
            previous_direction=previous_direction,
        )
        timeframe = best_score.timeframe if best_score else (candidates[0].timeframe if candidates else "5m")
        is_stale = as_of is not None and (now - as_of).total_seconds() > stale_after_seconds(timeframe)
        evidence = build_evidence_detail(
            provider_code=provider_code,
            direction=direction,
            activity_score=activity_score,
            persistence_windows=active_persistence,
            best_score=best_score,
            candidates=candidates,
            detectors=detector_items,
            timeframes=tf_items,
            as_of=as_of,
            is_delayed=provenance.delayed,
            is_stale=is_stale,
            is_synthetic=provenance.synthetic,
            now=now,
        )

        return ValidatedStockSignal(
            instrument_key=instrument_key,
            symbol=symbol,
            exchange=exchange,
            market=market,
            provider_code=provider_code,
            direction=direction,
            buying_score=buying_score,
            selling_score=selling_score,
            activity_score=round(activity_score, 2),
            activity_intensity=activity_intensity,
            evidence_confidence=evidence_confidence,
            persistence_windows=active_persistence,
            watchlist_priority=watchlist_priority,
            confirmed_timeframes_count=confirmed_tfs,
            previous_activity_score=previous_activity_score,
            coverage_status=coverage_status,
            detector_contributions=detector_items,
            timeframe_confirmations=tf_items,
            data_provenance=provenance,
            evidence=evidence,
            data_classification=data_cls,
            evaluated_at=now,
        )

    def _count_persistent_windows(
        self,
        *,
        best_score: FlowStrengthScoreResult | None,
        direction: SurveillanceDirection,
        activity_score: float,
        confirmations: list[MultiTimeframeConfirmationResult],
        as_of: datetime | None,
        previous_persistence: int,
        previous_as_of: datetime | None,
        previous_direction: SurveillanceDirection | None,
    ) -> int:
        """Count how many different data windows in a row showed this activity.

        Checking the same window again is not new evidence, so it never raises the count.
        """
        if activity_score < 50.0 or direction not in (SurveillanceDirection.BUY, SurveillanceDirection.SELL):
            return 0
        if best_score is not None and self.flow_strength_service is not None:
            history = self.flow_strength_service.engine.get_instrument_history(
                best_score.provider_instrument_key, timeframe=best_score.timeframe
            )
            by_window = {
                h.window_end: h for h in history if h.provider_code == best_score.provider_code
            }
            if len(by_window) >= 2:
                count = 0
                for end in sorted(by_window, reverse=True):
                    h = by_window[end]
                    side, other = (
                        (h.buying_strength, h.selling_strength)
                        if direction == SurveillanceDirection.BUY
                        else (h.selling_strength, h.buying_strength)
                    )
                    if side < 50.0 or side < other + 5.0:
                        break
                    count += 1
                return max(1, count)
        if previous_direction == direction and previous_persistence > 0:
            is_new_window = as_of is not None and (previous_as_of is None or as_of > previous_as_of)
            seen = previous_persistence + (1 if is_new_window else 0)
        else:
            seen = 1
        aligned = max(
            (
                c.consecutive_aligned_evaluations
                for c in confirmations
                if _map_direction(c.overall_direction.value) == direction
            ),
            default=0,
        )
        return max(seen, aligned)

    def _matching_candidates(
        self, instrument_key: str, scope: DataAccessScope
    ) -> list[InstitutionalActivityCandidateSchema]:
        if self.institutional_service is None:
            return []
        cands = self.institutional_service.engine.list_candidates()
        out = [
            c
            for c in cands
            if key_matches(instrument_key, c.provider_instrument_key, market=c.market)
            and c.lifecycle_status not in (CandidateLifecycleStatus.INVALIDATED, CandidateLifecycleStatus.RESOLVED)
        ]
        if scope != DataAccessScope.PERSONAL:
            out = [c for c in out if c.data_classification != DataClassification.PERSONAL_RESTRICTED]
        return out

    def _matching_scores(self, instrument_key: str, scope: DataAccessScope) -> list[FlowStrengthScoreResult]:
        if self.flow_strength_service is None:
            return []
        scores = [
            s
            for s in self.flow_strength_service.engine.list_latest_scores()
            if key_matches(instrument_key, s.provider_instrument_key, exchange=s.exchange, market=s.market)
        ]
        if scope != DataAccessScope.PERSONAL:
            scores = [s for s in scores if s.data_classification != DataClassification.PERSONAL_RESTRICTED]
        return scores

    def _matching_confirmations(
        self, instrument_key: str, scope: DataAccessScope
    ) -> list[MultiTimeframeConfirmationResult]:
        if self.confirmation_service is None:
            return []
        items = [
            c
            for c in self.confirmation_service.engine.list_latest()
            if key_matches(instrument_key, c.provider_instrument_key, exchange=c.exchange, market=c.market)
        ]
        if scope != DataAccessScope.PERSONAL:
            items = [c for c in items if c.data_classification != DataClassification.PERSONAL_RESTRICTED]
        return items

    @staticmethod
    def _resolve_provider(
        candidates: list[InstitutionalActivityCandidateSchema],
        scores: list[FlowStrengthScoreResult],
        confirmations: list[MultiTimeframeConfirmationResult],
    ) -> str:
        if scores:
            return scores[0].provider_code
        if candidates:
            return candidates[0].provider_code
        if confirmations:
            return confirmations[0].provider_code
        return "UNKNOWN"

    @staticmethod
    def _resolve_market(
        candidates: list[InstitutionalActivityCandidateSchema],
        scores: list[FlowStrengthScoreResult],
        confirmations: list[MultiTimeframeConfirmationResult],
    ) -> str:
        if scores:
            return scores[0].market
        if candidates:
            return candidates[0].market
        if confirmations:
            return confirmations[0].market
        return "INDIA"

    @staticmethod
    def _resolve_classification(
        candidates: list[InstitutionalActivityCandidateSchema],
        scores: list[FlowStrengthScoreResult],
        confirmations: list[MultiTimeframeConfirmationResult],
    ) -> DataClassification:
        for coll in (scores, candidates, confirmations):
            for item in coll:
                if item.data_classification == DataClassification.PERSONAL_RESTRICTED:
                    return DataClassification.PERSONAL_RESTRICTED
        if scores:
            return scores[0].data_classification
        if candidates:
            return candidates[0].data_classification
        if confirmations:
            return confirmations[0].data_classification
        return DataClassification.LICENSED_RESTRICTED

    @staticmethod
    def _pick_best_score(scores: list[FlowStrengthScoreResult], now: datetime) -> FlowStrengthScoreResult | None:
        """Use the strongest usable score, and prefer current windows over old ones."""
        usable = [s for s in scores if s.score_status in (ScoreStatus.READY, ScoreStatus.PROVISIONAL, ScoreStatus.STALE)]
        if not usable:
            return None

        def is_current(s: FlowStrengthScoreResult) -> bool:
            return (
                s.score_status != ScoreStatus.STALE
                and (now - s.window_end).total_seconds() <= stale_after_seconds(s.timeframe)
            )

        return max(usable, key=lambda s: (is_current(s), max(s.buying_strength, s.selling_strength)))

    @staticmethod
    def _resolve_direction(
        best_score: FlowStrengthScoreResult | None,
        candidates: list[InstitutionalActivityCandidateSchema],
        confirmations: list[MultiTimeframeConfirmationResult],
    ) -> SurveillanceDirection:
        if best_score is not None:
            if best_score.buying_strength >= best_score.selling_strength + 5.0 and best_score.buying_strength > 0:
                return SurveillanceDirection.BUY
            if best_score.selling_strength >= best_score.buying_strength + 5.0 and best_score.selling_strength > 0:
                return SurveillanceDirection.SELL
        if confirmations:
            mapped = _map_direction(confirmations[0].overall_direction.value)
            if mapped != SurveillanceDirection.UNKNOWN:
                return mapped
        if candidates:
            top = max(candidates, key=lambda c: c.confidence_score)
            return _map_direction(top.direction.value)
        return SurveillanceDirection.UNKNOWN

    @staticmethod
    def _build_detector_contributions(
        candidates: list[InstitutionalActivityCandidateSchema],
    ) -> list[DetectorContributionItem]:
        by_name: dict[str, DetectorContributionItem] = {}
        for cand in candidates:
            for ev in cand.evidence_records:
                if ev.status != DetectorStatus.TRIGGERED:
                    continue  # "Not enough data" is not evidence.
                conf_pct = round(ev.confidence_score * 100.0 if ev.confidence_score <= 1.0 else ev.confidence_score, 2)
                prev = by_name.get(ev.detector_name)
                if prev is None or conf_pct > prev.confidence_score:
                    by_name[ev.detector_name] = DetectorContributionItem(
                        detector_name=ev.detector_name,
                        status=ev.status.value,
                        direction=_map_direction(ev.direction.value),
                        observed_metric=ev.observed_metric,
                        baseline_metric=ev.baseline_metric,
                        measured_deviation=ev.measured_deviation,
                        confidence_score=conf_pct,
                        reason_codes=list(ev.reason_codes),
                    )
        return sorted(by_name.values(), key=lambda x: x.confidence_score, reverse=True)

    @staticmethod
    def _build_timeframe_confirmations(
        confirmations: list[MultiTimeframeConfirmationResult],
        scores: list[FlowStrengthScoreResult],
    ) -> list[TimeframeConfirmationItem]:
        items: dict[str, TimeframeConfirmationItem] = {}
        for conf in confirmations:
            for ev in conf.timeframe_evaluations:
                confirmed = ev.eligibility == TimeframeEligibility.ELIGIBLE and ev.direction.value in ("BUY", "SELL")
                items[ev.timeframe] = TimeframeConfirmationItem(
                    timeframe=ev.timeframe,
                    direction=_map_direction(ev.direction.value),
                    buying_strength=round(ev.buying_strength or 0.0, 2),
                    selling_strength=round(ev.selling_strength or 0.0, 2),
                    confirmed=confirmed,
                )
        for sc in scores:
            if sc.timeframe not in items:
                d = (
                    SurveillanceDirection.BUY
                    if sc.buying_strength >= sc.selling_strength + 5.0
                    else (
                        SurveillanceDirection.SELL
                        if sc.selling_strength >= sc.buying_strength + 5.0
                        else SurveillanceDirection.NEUTRAL
                    )
                )
                items[sc.timeframe] = TimeframeConfirmationItem(
                    timeframe=sc.timeframe,
                    direction=d,
                    buying_strength=round(sc.buying_strength, 2),
                    selling_strength=round(sc.selling_strength, 2),
                    confirmed=max(sc.buying_strength, sc.selling_strength) >= 55.0,
                )
        order = {"1m": 1, "5m": 2, "15m": 3, "1h": 4, "4h": 5, "1d": 6}
        return sorted(items.values(), key=lambda x: order.get(x.timeframe, 99))

    def _build_provenance(
        self,
        *,
        provider_code: str,
        data_cls: DataClassification,
        best_score: FlowStrengthScoreResult | None,
        candidates: list[InstitutionalActivityCandidateSchema],
        now: datetime,
    ) -> ProvenancePayload:
        watermark = (
            (best_score.source_watermark or best_score.window_end)
            if best_score
            else max((c.source_watermark for c in candidates if c.source_watermark), default=None)
        )
        references = [c.entitlement_reference for c in candidates]
        if best_score is not None:
            references.append(best_score.entitlement_reference)
        is_synthetic = any("synthetic" in (r or "").lower() for r in references)
        is_delayed = False
        if watermark is not None and (now - watermark).total_seconds() > self.delayed_threshold_seconds:
            is_delayed = True
        if best_score and best_score.score_status == ScoreStatus.STALE:
            is_delayed = True

        cap = get_provider_trade_capability(provider_code) if provider_code != "UNKNOWN" else None
        # Without a timestamp the data's age is unknown, so it cannot count as verified.
        verified_exec = bool(
            cap and cap.trade_level_supported and watermark is not None and not is_synthetic and not is_delayed
        )

        if is_synthetic:
            kind = ProvenanceKind.SYNTHETIC
            note = "Synthetic fixture or replay telemetry — isolated from genuine market conclusions."
        elif is_delayed:
            kind = ProvenanceKind.DELAYED
            note = "Derived from delayed market feed; freshness threshold exceeded."
        elif verified_exec:
            kind = ProvenanceKind.VERIFIED_EXECUTION
            note = "Derived from execution-level classified trade flow; still does not prove identifiable institutional identity."
        else:
            kind = ProvenanceKind.INFERRED_ACTIVITY
            note = "Inferred from multi-detector volume/flow metrics (quotes/bars are non-execution inputs); not confirmed institutional identity."

        return ProvenancePayload(
            kind=kind,
            provider_code=provider_code,
            data_classification=data_cls,
            verified_execution=verified_exec,
            inferred_activity=not is_synthetic,
            delayed=is_delayed,
            synthetic=is_synthetic,
            unavailable=False,
            source_watermark=watermark,
            note=note,
        )

    @staticmethod
    def _unavailable_signal(
        *,
        instrument_key: str,
        symbol: str,
        exchange: str,
        market: str,
        provider_code: str,
        watchlist_priority: bool,
        coverage_status: str,
        note: str,
        now: datetime,
    ) -> ValidatedStockSignal:
        return ValidatedStockSignal(
            instrument_key=instrument_key,
            symbol=symbol,
            exchange=exchange,
            market=market,
            provider_code=provider_code,
            direction=SurveillanceDirection.UNKNOWN,
            watchlist_priority=watchlist_priority,
            coverage_status=coverage_status,
            data_provenance=ProvenancePayload(
                kind=ProvenanceKind.UNAVAILABLE,
                provider_code=provider_code,
                verified_execution=False,
                inferred_activity=False,
                unavailable=True,
                note=note,
            ),
            evidence=EvidenceDetail(missing=[note], why=["There is no usable data for this stock right now."]),
            evaluated_at=now,
        )
