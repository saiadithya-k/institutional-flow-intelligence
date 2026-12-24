"""Deterministic SectorMarketAggregationEngine for M2.3.6."""

from collections import deque
from datetime import datetime, timezone
import time

from app.entitlements.enums import DataClassification
from app.market_data.aggregation.classification import (
    SectorClassificationRegistry,
    UNCLASSIFIED_SECTOR_ID,
    UNCLASSIFIED_SECTOR_NAME,
)
from app.market_data.aggregation.enums import (
    AggregationStatus,
    ExclusionReason,
    WeightingMode,
)
from app.market_data.aggregation.market_aggregation import aggregate_market
from app.market_data.aggregation.quality import filter_eligible_company_inputs
from app.market_data.aggregation.schemas import (
    AggregationConfig,
    AggregationMetrics,
    CompanyFlowInput,
    ExcludedObservation,
    MarketAggregationResult,
    SectorAggregationResult,
)
from app.market_data.aggregation.sector_aggregation import aggregate_sector

# Results kept per key for the history views.
MAX_HISTORY = 200


class SectorMarketAggregationEngine:
    """Aggregates M2.3.4 & M2.3.5 outputs into independent sector and market intelligence."""

    def __init__(
        self,
        *,
        classification_registry: SectorClassificationRegistry | None = None,
        config: AggregationConfig | None = None,
    ) -> None:
        self.classification_registry = classification_registry or SectorClassificationRegistry()
        self.config = config or AggregationConfig()
        self._latest_sectors: dict[tuple[str, str, str, str], SectorAggregationResult] = {}
        self._latest_markets: dict[tuple[str, str, str], MarketAggregationResult] = {}
        self._history: dict[tuple[str, str, str], deque[MarketAggregationResult]] = {}
        self.metrics = AggregationMetrics()
        self._total_latency_ms: float = 0.0

    def evaluate_market(
        self,
        *,
        provider_code: str,
        market: str,
        currency: str,
        timeframe: str,
        company_inputs: list[CompanyFlowInput],
        evaluation_cutoff: datetime,
        requested_weighting: WeightingMode = WeightingMode.EQUAL_WEIGHT,
        data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
        entitlement_reference: str | None = None,
    ) -> MarketAggregationResult:
        """Evaluate all sectors and the overall market for a single (market, currency, timeframe)."""
        t0 = time.perf_counter()
        cutoff_utc = (
            evaluation_cutoff
            if evaluation_cutoff.tzinfo is not None
            else evaluation_cutoff.replace(tzinfo=timezone.utc)
        )
        mkt = market.strip().upper()
        ccy = currency.strip().upper()
        tf = timeframe.strip().lower()

        eligible_all, excluded_all, excl_counts = filter_eligible_company_inputs(
            inputs=company_inputs,
            target_market=mkt,
            target_currency=ccy,
            target_timeframe=tf,
            evaluation_cutoff=cutoff_utc,
        )

        # Group classified inputs by sector_id as of evaluation_cutoff; UNCLASSIFIED excluded from sectors
        sector_eligible: dict[str, list[CompanyFlowInput]] = {}
        sector_names: dict[str, str] = {}
        sector_expected: dict[str, int] = {}
        sector_excluded: dict[str, list[ExcludedObservation]] = {}
        classified_count = 0
        unclassified_count = 0

        # Track expected counts across all market-matching inputs
        seen_expected: set[str] = set()
        for inp in company_inputs:
            if inp.market.strip().upper() != mkt or inp.provider_instrument_key in seen_expected:
                continue
            seen_expected.add(inp.provider_instrument_key)
            cls_rec = self.classification_registry.resolve_as_of(
                provider_instrument_key=inp.provider_instrument_key,
                market=mkt,
                as_of=cutoff_utc,
            )
            if cls_rec is not None:
                classified_count += 1
                sector_names[cls_rec.sector_id] = cls_rec.sector_name
                sector_expected[cls_rec.sector_id] = sector_expected.get(cls_rec.sector_id, 0) + 1
            else:
                unclassified_count += 1

        excl_by_key = {e.entity_key: e for e in excluded_all}
        for key, e in excl_by_key.items():
            cls_rec = self.classification_registry.resolve_as_of(
                provider_instrument_key=key,
                market=mkt,
                as_of=cutoff_utc,
            )
            if cls_rec is not None:
                sector_excluded.setdefault(cls_rec.sector_id, []).append(e)

        for item in eligible_all:
            cls_rec = self.classification_registry.resolve_as_of(
                provider_instrument_key=item.provider_instrument_key,
                market=mkt,
                as_of=cutoff_utc,
            )
            if cls_rec is None:
                excluded_all.append(
                    ExcludedObservation(
                        entity_key=item.provider_instrument_key,
                        provider_code=item.provider_code,
                        reason=ExclusionReason.UNCLASSIFIED_SECTOR,
                        details=f"No active sector classification as of {cutoff_utc.isoformat()}",
                    )
                )
                continue
            sector_eligible.setdefault(cls_rec.sector_id, []).append(item)

        all_sector_ids = sorted(set(sector_expected.keys()) | set(sector_eligible.keys()))
        sector_results: list[SectorAggregationResult] = []
        for sid in all_sector_ids:
            s_res = aggregate_sector(
                sector_id=sid,
                sector_name=sector_names.get(sid, sid),
                market=mkt,
                currency=ccy,
                timeframe=tf,
                provider_code=provider_code,
                evaluation_cutoff=cutoff_utc,
                expected_company_count=sector_expected.get(sid, 0),
                classified_company_count=sector_expected.get(sid, 0),
                eligible_inputs=sector_eligible.get(sid, []),
                excluded_observations=sector_excluded.get(sid, []),
                requested_weighting=requested_weighting,
                config=self.config,
                data_classification=data_classification,
                entitlement_reference=entitlement_reference,
            )
            sector_results.append(s_res)
            self._latest_sectors[(provider_code, mkt, sid, tf)] = s_res
            self.metrics.sector_aggregations_calculated += 1

        eligible_in_sectors = sum(s.eligible_company_count for s in sector_results)
        mkt_res = aggregate_market(
            market=mkt,
            currency=ccy,
            timeframe=tf,
            provider_code=provider_code,
            evaluation_cutoff=cutoff_utc,
            sector_results=sector_results,
            expected_instrument_count=len(seen_expected),
            classified_instrument_count=classified_count,
            eligible_instrument_count=eligible_in_sectors,
            exclusion_counts=excl_counts,
            excluded_observations=excluded_all,
            config=self.config,
            data_classification=data_classification,
            entitlement_reference=entitlement_reference,
        )

        # Update observability
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.metrics.market_aggregations_calculated += 1
        total_ops = self.metrics.market_aggregations_calculated
        self._total_latency_ms += elapsed_ms
        self.metrics.avg_calculation_latency_ms = round(self._total_latency_ms / total_ops, 4)
        if mkt_res.status == AggregationStatus.DEGRADED:
            self.metrics.degraded_aggregations += 1
        elif mkt_res.status == AggregationStatus.INSUFFICIENT_DATA:
            self.metrics.insufficient_data_aggregations += 1
        self.metrics.excluded_observations_total += len(excluded_all)
        self.metrics.unclassified_instruments_total += unclassified_count
        self.metrics.currency_mismatch_exclusions += excl_counts.get("currency_mismatch", 0)
        self.metrics.lookahead_exclusions += excl_counts.get("lookahead", 0)
        if data_classification == DataClassification.PERSONAL_RESTRICTED:
            self.metrics.personal_aggregation_counts += 1
        else:
            self.metrics.shared_aggregation_counts += 1

        self._latest_markets[(provider_code, mkt, tf)] = mkt_res
        self._add_history(mkt_res)
        return mkt_res

    def _add_history(self, result: MarketAggregationResult) -> None:
        key = (result.provider_code, result.market, result.timeframe)
        self._history.setdefault(key, deque(maxlen=MAX_HISTORY)).append(result)

    def restore_sector(self, result: SectorAggregationResult) -> None:
        self._latest_sectors[
            (result.provider_code, result.market, result.sector_id, result.timeframe)
        ] = result

    def restore_market(self, result: MarketAggregationResult) -> None:
        self._latest_markets[(result.provider_code, result.market, result.timeframe)] = result
        self._add_history(result)

    def list_sectors(self) -> list[SectorAggregationResult]:
        return list(self._latest_sectors.values())

    def get_sector(self, sector_id: str) -> list[SectorAggregationResult]:
        return [s for s in self._latest_sectors.values() if s.sector_id == sector_id]

    def list_markets(self) -> list[MarketAggregationResult]:
        return list(self._latest_markets.values())

    def get_market(self, market_id: str) -> list[MarketAggregationResult]:
        mkt = market_id.strip().upper()
        return [m for m in self._latest_markets.values() if m.market == mkt]

    def get_history(self) -> list[MarketAggregationResult]:
        return sorted((m for results in self._history.values() for m in results), key=lambda m: m.evaluation_cutoff)
