"""UniverseMonitor tracking eligible market coverage and non-starving instrument queues."""

from datetime import datetime, timezone
import hashlib

from app.entitlements.enums import DataAccessScope, DataClassification
from app.market_data.confirmation.service import MultiTimeframeConfirmationService
from app.market_data.flow_scoring.service import FlowStrengthScoringService
from app.market_data.institutional.service import InstitutionalActivityService
from app.surveillance.schemas import SurveillanceStockStateSchema, ValidatedStockSignal


class UniverseMonitor:
    """Maintains eligible market universe and per-scope stock surveillance state."""

    def __init__(
        self,
        *,
        institutional_service: InstitutionalActivityService | None = None,
        flow_strength_service: FlowStrengthScoringService | None = None,
        confirmation_service: MultiTimeframeConfirmationService | None = None,
    ) -> None:
        self.institutional_service = institutional_service
        self.flow_strength_service = flow_strength_service
        self.confirmation_service = confirmation_service
        self._states: dict[tuple[str, str], SurveillanceStockStateSchema] = {}
        self._processed_digests: dict[tuple[str, str], str] = {}
        self._previous_scores: dict[tuple[str, str], float] = {}

    def discover_eligible_instruments(
        self,
        *,
        scope: DataAccessScope,
        watchlist_keys: set[str],
    ) -> list[str]:
        """Return unique instrument keys with priority watchlist items first and fair universe budget."""
        universe: set[str] = set(watchlist_keys)

        if self.institutional_service is not None:
            for cand in self.institutional_service.engine.list_candidates():
                if scope != DataAccessScope.PERSONAL and cand.data_classification == DataClassification.PERSONAL_RESTRICTED:
                    continue
                universe.add(cand.provider_instrument_key)

        if self.flow_strength_service is not None:
            for sc in self.flow_strength_service.engine.list_latest_scores():
                if scope != DataAccessScope.PERSONAL and sc.data_classification == DataClassification.PERSONAL_RESTRICTED:
                    continue
                universe.add(sc.provider_instrument_key)

        if self.confirmation_service is not None:
            for conf in self.confirmation_service.engine.list_latest():
                if scope != DataAccessScope.PERSONAL and conf.data_classification == DataClassification.PERSONAL_RESTRICTED:
                    continue
                universe.add(conf.provider_instrument_key)

        priority_sorted = sorted(k for k in universe if k in watchlist_keys)
        non_priority_sorted = sorted(k for k in universe if k not in watchlist_keys)

        # Interleave so background universe never starves even under very large watchlists
        if not priority_sorted or not non_priority_sorted:
            return priority_sorted + non_priority_sorted

        ordered: list[str] = []
        p_idx = 0
        u_idx = 0
        while p_idx < len(priority_sorted) or u_idx < len(non_priority_sorted):
            for _ in range(3):
                if p_idx < len(priority_sorted):
                    ordered.append(priority_sorted[p_idx])
                    p_idx += 1
            if u_idx < len(non_priority_sorted):
                ordered.append(non_priority_sorted[u_idx])
                u_idx += 1
        return ordered

    def compute_signal_digest(self, signal: ValidatedStockSignal) -> str:
        raw = (
            f"{signal.instrument_key}|{signal.direction.value}|{signal.buying_score:.2f}|"
            f"{signal.selling_score:.2f}|{signal.evidence_confidence:.2f}|"
            f"{signal.confirmed_timeframes_count}|{signal.watchlist_priority}|"
            f"{signal.data_provenance.kind.value}|{signal.persistence_windows}"
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def is_duplicate_evaluation(self, owner_scope_key: str, signal: ValidatedStockSignal) -> bool:
        digest = self.compute_signal_digest(signal)
        prev = self._processed_digests.get((owner_scope_key, signal.instrument_key))
        return prev == digest

    def record_state(
        self,
        owner_scope_key: str,
        signal: ValidatedStockSignal,
        *,
        active_alert_count: int = 0,
    ) -> SurveillanceStockStateSchema:
        key = (owner_scope_key, signal.instrument_key)
        self._processed_digests[key] = self.compute_signal_digest(signal)
        self._previous_scores[key] = signal.activity_score
        state = SurveillanceStockStateSchema(
            instrument_key=signal.instrument_key,
            symbol=signal.symbol,
            exchange=signal.exchange,
            market=signal.market,
            provider_code=signal.provider_code,
            direction=signal.direction,
            buying_score=signal.buying_score,
            selling_score=signal.selling_score,
            activity_intensity=signal.activity_intensity,
            evidence_confidence=signal.evidence_confidence,
            persistence_windows=signal.persistence_windows,
            watchlist_priority=signal.watchlist_priority,
            active_alert_count=active_alert_count,
            coverage_status=signal.coverage_status,
            provenance_kind=signal.data_provenance.kind,
            detector_contributions=signal.detector_contributions,
            timeframe_confirmations=signal.timeframe_confirmations,
            data_provenance=signal.data_provenance,
            last_evaluated_at=signal.evaluated_at or datetime.now(timezone.utc),
        )
        self._states[key] = state
        return state

    def get_previous_score(self, owner_scope_key: str, instrument_key: str) -> float | None:
        return self._previous_scores.get((owner_scope_key, instrument_key))

    def get_state(self, owner_scope_key: str, instrument_key: str) -> SurveillanceStockStateSchema | None:
        return self._states.get((owner_scope_key, instrument_key))

    def list_states(self, owner_scope_key: str) -> list[SurveillanceStockStateSchema]:
        return sorted(
            (st for (scope_key, _), st in self._states.items() if scope_key == owner_scope_key),
            key=lambda s: (not s.watchlist_priority, -max(s.buying_score, s.selling_score), s.symbol),
        )
