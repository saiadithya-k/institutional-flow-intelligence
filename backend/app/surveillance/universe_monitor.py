"""UniverseMonitor: which watchlist stocks to check, and their latest surveillance state."""

from datetime import datetime, timezone
import hashlib

from app.entitlements.enums import DataAccessScope
from app.market_data.confirmation.service import MultiTimeframeConfirmationService
from app.market_data.flow_scoring.service import FlowStrengthScoringService
from app.market_data.institutional.service import InstitutionalActivityService
from app.surveillance.schemas import SurveillanceStockStateSchema, ValidatedStockSignal


class UniverseMonitor:
    """Lists the watchlist stocks to check and keeps each user's latest state for them."""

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
        """Return the watchlist instruments. Surveillance never scans the rest of the market."""
        return sorted(watchlist_keys)

    def forget_unwatched(self, owner_scope_key: str, watchlist_keys: set[str]) -> list[str]:
        """Drop saved states of instruments that are no longer on a watchlist, and return their keys."""
        gone = [k for (o, k) in self._states if o == owner_scope_key and k not in watchlist_keys]
        for key in gone:
            for store in (self._states, self._processed_digests, self._previous_scores):
                store.pop((owner_scope_key, key), None)
        return gone

    def forget_evaluations(self, owner_scope_key: str) -> None:
        for key in [k for k in self._processed_digests if k[0] == owner_scope_key]:
            del self._processed_digests[key]

    def compute_signal_digest(self, signal: ValidatedStockSignal) -> str:
        raw = (
            f"{signal.instrument_key}|{signal.direction.value}|{signal.buying_score:.2f}|"
            f"{signal.selling_score:.2f}|{signal.evidence_confidence:.2f}|"
            f"{signal.confirmed_timeframes_count}|{signal.watchlist_priority}|"
            f"{signal.data_provenance.kind.value}|{signal.persistence_windows}|"
            f"{signal.evidence.freshness}|{signal.data_provenance.source_watermark}"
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
        state = self.build_state(signal, active_alert_count=active_alert_count)
        self._states[key] = state
        return state

    @staticmethod
    def build_state(signal: ValidatedStockSignal, *, active_alert_count: int = 0) -> SurveillanceStockStateSchema:
        return SurveillanceStockStateSchema(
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
            evidence=signal.evidence,
            last_evaluated_at=signal.evaluated_at or datetime.now(timezone.utc),
        )

    def get_previous_score(self, owner_scope_key: str, instrument_key: str) -> float | None:
        return self._previous_scores.get((owner_scope_key, instrument_key))

    def get_state(self, owner_scope_key: str, instrument_key: str) -> SurveillanceStockStateSchema | None:
        return self._states.get((owner_scope_key, instrument_key))

    def list_states(self, owner_scope_key: str) -> list[SurveillanceStockStateSchema]:
        return sorted(
            (st for (scope_key, _), st in self._states.items() if scope_key == owner_scope_key),
            key=lambda s: (not s.watchlist_priority, -max(s.buying_score, s.selling_score), s.symbol),
        )
