"""Deterministic LeaderboardRankingEngine for M2.3.7."""

from collections import deque
from datetime import datetime, timedelta, timezone

from app.entitlements.enums import DataClassification
from app.market_data.aggregation.schemas import MarketAggregationResult
from app.market_data.leaderboards.enums import (
    CompanyLeaderboardCategory,
    MovementStatus,
    SectorLeaderboardCategory,
    SnapshotStatus,
)
from app.market_data.leaderboards.explanations import (
    build_company_entry_explanation,
    build_sector_entry_explanation,
)
from app.market_data.leaderboards.policies import (
    compute_company_ranking_score,
    compute_sector_ranking_score,
    evaluate_company_eligibility,
    evaluate_sector_eligibility,
)
from app.market_data.leaderboards.schemas import (
    AllMarketOverviewResult,
    CompanyRankingCandidate,
    ExcludedLeaderboardCandidate,
    LeaderboardEntry,
    LeaderboardMetrics,
    LeaderboardSnapshot,
    MarketOverviewSection,
    RankingPolicy,
    SectorRankingCandidate,
)
from app.market_data.leaderboards.stability import RankStabilityTracker

_MARKET_EXCHANGES: dict[str, set[str]] = {
    "UNITED_STATES": {"NASDAQ", "NYSE", "AMEX", "IEX"},
    "INDIA": {"NSE", "BSE"},
    "CRYPTO": {"BINANCE", "COINBASE", "KRAKEN"},
}


def validate_filter_combination(
    *,
    market: str | None = None,
    exchange: str | None = None,
    top_n: int = 20,
    policy: RankingPolicy | None = None,
) -> None:
    pol = policy or RankingPolicy()
    if top_n not in pol.allowed_top_n:
        raise ValueError(f"Unsupported top_n={top_n}. Allowed values: {pol.allowed_top_n}.")
    if market and exchange:
        mkt = market.strip().upper()
        ex = exchange.strip().upper()
        allowed = _MARKET_EXCHANGES.get(mkt)
        if allowed is not None and ex not in allowed:
            raise ValueError(f"Incompatible filter combination: exchange '{ex}' does not belong to market '{mkt}'.")

# Results kept per key for the history views.
MAX_HISTORY = 50


class LeaderboardRankingEngine:
    """Produces deterministic company, sector, and normalized all-market leaderboards."""

    def __init__(self, policy: RankingPolicy | None = None) -> None:
        self.policy = policy or RankingPolicy()
        self.stability = RankStabilityTracker(self.policy)
        self._latest_snapshots: dict[str, LeaderboardSnapshot] = {}
        self._history: dict[str, deque[LeaderboardSnapshot]] = {}
        self.metrics = LeaderboardMetrics()

    def generate_company_leaderboard(
        self,
        *,
        category: CompanyLeaderboardCategory,
        market: str,
        currency: str,
        timeframe: str,
        candidates: list[CompanyRankingCandidate],
        evaluation_cutoff: datetime,
        top_n: int = 20,
        exchange: str | None = None,
        sector: str | None = None,
        asset_class: str | None = None,
        data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
        entitlement_reference: str | None = None,
    ) -> LeaderboardSnapshot:
        validate_filter_combination(market=market, exchange=exchange, top_n=top_n, policy=self.policy)
        cutoff_utc = evaluation_cutoff if evaluation_cutoff.tzinfo else evaluation_cutoff.replace(tzinfo=timezone.utc)
        mkt = market.strip().upper()
        ccy = currency.strip().upper()
        tf = timeframe.strip().lower()
        lb_id = f"COMPANY:{category.value}:{mkt}:{tf}:{top_n}"

        seen_ids: set[str] = set()
        eligible_rows: list[tuple[tuple[float, float, float, str], LeaderboardEntry]] = []
        excluded: list[ExcludedLeaderboardCandidate] = []

        for cand in candidates:
            sc = cand.score
            eid = sc.provider_instrument_key.strip()
            if eid in seen_ids:
                continue
            if sc.market.strip().upper() != mkt:
                excluded.append(ExcludedLeaderboardCandidate(entity_id=eid, provider_code=sc.provider_code, reason="MARKET_MISMATCH", details=f"{sc.market} != {mkt}"))
                continue
            if sc.currency.strip().upper() != ccy:
                excluded.append(ExcludedLeaderboardCandidate(entity_id=eid, provider_code=sc.provider_code, reason="CURRENCY_MISMATCH", details=f"{sc.currency} != {ccy}"))
                continue
            if sc.timeframe.strip().lower() != tf:
                excluded.append(ExcludedLeaderboardCandidate(entity_id=eid, provider_code=sc.provider_code, reason="TIMEFRAME_MISMATCH", details=f"{sc.timeframe} != {tf}"))
                continue
            if exchange and sc.exchange.strip().upper() != exchange.strip().upper():
                continue
            if sector and (cand.sector_id or "").strip() != sector.strip():
                continue
            if asset_class and cand.asset_class.strip().upper() != asset_class.strip().upper():
                continue

            ok, reason = evaluate_company_eligibility(
                candidate=cand,
                category=category,
                policy=self.policy,
                evaluation_cutoff=cutoff_utc,
            )
            seen_ids.add(eid)
            if not ok:
                excluded.append(
                    ExcludedLeaderboardCandidate(
                        entity_id=eid,
                        provider_code=sc.provider_code,
                        reason=reason or "INELIGIBLE",
                        details=f"Excluded from {category.value}",
                    )
                )
                continue

            r_score = compute_company_ranking_score(candidate=cand, category=category)
            conf = cand.confirmation
            c_flags = [c.conflict_type.value for c in conf.conflicts] if conf else []
            c_str = conf.overall_confirmation_strength if conf else None
            expl = build_company_entry_explanation(
                category=category,
                entity_id=eid,
                buying=sc.buying_strength,
                selling=sc.selling_strength,
                activity=sc.activity_intensity,
                confidence=sc.evidence_confidence,
                conf_strength=c_str,
                conflict_flags=c_flags,
            )

            entry = LeaderboardEntry(
                entity_id=eid,
                entity_name=eid,
                entity_type="COMPANY",
                provider_code=sc.provider_code,
                market=mkt,
                exchange=sc.exchange,
                currency=ccy,
                sector_id=cand.sector_id,
                asset_class=cand.asset_class,
                timeframe=tf,
                rank=1,
                raw_rank=1,
                first_appeared_at=cutoff_utc,
                ranking_score=r_score,
                buying_strength=sc.buying_strength,
                selling_strength=sc.selling_strength,
                activity_intensity=sc.activity_intensity,
                net_directional_bias=sc.net_directional_bias,
                evidence_confidence=sc.evidence_confidence,
                data_coverage=sc.data_coverage,
                confirmation_strength=c_str,
                confirmation_category=conf.confirmation_category if conf else None,
                lifecycle_status=conf.lifecycle_status if conf else None,
                confidence_band=sc.confidence_band,
                activity_band=sc.activity_intensity_band,
                conflict_flags=c_flags,
                explanation=expl,
                source_watermark=sc.source_watermark,
                data_classification=sc.data_classification,
            )
            # Deterministic descending sort with explicit tie-breakers
            sort_key = (-r_score, -sc.evidence_confidence, -sc.data_coverage, eid)
            eligible_rows.append((sort_key, entry))

        eligible_rows.sort(key=lambda pair: pair[0])
        top_raw = [pair[1] for pair in eligible_rows[:top_n]]

        entries, entered, exited, stab_cnt = self.stability.apply_movement_and_stability(
            leaderboard_id=lb_id,
            raw_sorted_entries=top_raw,
            evaluation_cutoff=cutoff_utc,
        )
        # Refresh explanation with movement info if moved
        entries = [
            e.model_copy(
                update={
                    "explanation": build_company_entry_explanation(
                        category=category,
                        entity_id=e.entity_id,
                        buying=e.buying_strength,
                        selling=e.selling_strength,
                        activity=e.activity_intensity,
                        confidence=e.evidence_confidence,
                        conf_strength=e.confirmation_strength,
                        conflict_flags=e.conflict_flags,
                        movement_status=e.movement_status,
                        rank_movement=e.rank_movement,
                    )
                }
            )
            for e in entries
        ]

        status = (
            SnapshotStatus.INSUFFICIENT_DATA
            if not entries
            else (SnapshotStatus.DEGRADED if excluded and len(entries) < 2 else SnapshotStatus.READY)
        )
        snap = LeaderboardSnapshot(
            leaderboard_id=lb_id,
            category=category.value,
            entity_type="COMPANY",
            market=mkt,
            currency=ccy,
            timeframe=tf,
            top_n=top_n,
            evaluation_cutoff=cutoff_utc,
            status=status,
            methodology=f"{category.value} ranked by composite ranking_score desc, confidence desc, coverage desc, entity_id asc",
            calculation_version=self.policy.calculation_version,
            total_candidates=len(seen_ids) + len(excluded),
            eligible_candidates=len(eligible_rows),
            excluded_candidates_count=len(excluded),
            avg_confidence=round(sum(e.evidence_confidence for e in entries) / len(entries), 2) if entries else 0.0,
            avg_coverage=round(sum(e.data_coverage for e in entries) / len(entries), 2) if entries else 0.0,
            entries=entries,
            entered_entities=entered,
            exited_entities=exited,
            excluded_candidates=excluded,
            data_classification=data_classification,
            entitlement_reference=entitlement_reference,
        )
        self._record_snapshot(snap, stab_cnt)
        return snap

    def generate_sector_leaderboard(
        self,
        *,
        category: SectorLeaderboardCategory,
        market: str,
        currency: str,
        timeframe: str,
        candidates: list[SectorRankingCandidate],
        evaluation_cutoff: datetime,
        top_n: int = 20,
        data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
        entitlement_reference: str | None = None,
    ) -> LeaderboardSnapshot:
        validate_filter_combination(market=market, top_n=top_n, policy=self.policy)
        cutoff_utc = evaluation_cutoff if evaluation_cutoff.tzinfo else evaluation_cutoff.replace(tzinfo=timezone.utc)
        mkt = market.strip().upper()
        ccy = currency.strip().upper()
        tf = timeframe.strip().lower()
        lb_id = f"SECTOR:{category.value}:{mkt}:{tf}:{top_n}"

        seen_ids: set[str] = set()
        eligible_rows: list[tuple[tuple[float, float, float, str], LeaderboardEntry]] = []
        excluded: list[ExcludedLeaderboardCandidate] = []

        for cand in candidates:
            sec = cand.sector
            sid = sec.sector_id.strip()
            if sid in seen_ids:
                continue
            if sec.market.strip().upper() != mkt or sec.currency.strip().upper() != ccy or sec.timeframe.strip().lower() != tf:
                continue

            ok, reason = evaluate_sector_eligibility(
                candidate=cand,
                category=category,
                policy=self.policy,
                evaluation_cutoff=cutoff_utc,
            )
            seen_ids.add(sid)
            if not ok:
                excluded.append(
                    ExcludedLeaderboardCandidate(
                        entity_id=sid,
                        provider_code=sec.provider_code,
                        reason=reason or "INELIGIBLE",
                        details=f"Excluded from {category.value}",
                    )
                )
                continue

            r_score = compute_sector_ranking_score(candidate=cand, category=category)
            expl = build_sector_entry_explanation(
                category=category,
                sector_name=sec.sector_name,
                buying=sec.sector_buying_strength,
                selling=sec.sector_selling_strength,
                breadth_cls=sec.breadth.breadth_classification.value,
                concentration=sec.concentration.concentration_score,
                confidence=sec.sector_evidence_confidence,
            )
            entry = LeaderboardEntry(
                entity_id=sid,
                entity_name=sec.sector_name,
                entity_type="SECTOR",
                provider_code=sec.provider_code,
                market=mkt,
                currency=ccy,
                sector_id=sid,
                timeframe=tf,
                rank=1,
                raw_rank=1,
                first_appeared_at=cutoff_utc,
                ranking_score=r_score,
                buying_strength=sec.sector_buying_strength,
                selling_strength=sec.sector_selling_strength,
                activity_intensity=sec.sector_activity_intensity,
                net_directional_bias=sec.sector_net_directional_bias,
                evidence_confidence=sec.sector_evidence_confidence,
                data_coverage=round(sec.eligible_company_coverage * 100.0, 2),
                confirmation_strength=sec.sector_confirmation_strength,
                breadth_classification=sec.breadth.breadth_classification.value,
                concentration_score=sec.concentration.concentration_score,
                conflict_flags=list(sec.timeframe_summary.disagreements),
                explanation=expl,
                source_watermark=sec.source_watermark,
                data_classification=sec.data_classification,
            )
            sort_key = (-r_score, -sec.sector_evidence_confidence, -sec.eligible_company_coverage, sid)
            eligible_rows.append((sort_key, entry))

        eligible_rows.sort(key=lambda pair: pair[0])
        top_raw = [pair[1] for pair in eligible_rows[:top_n]]

        entries, entered, exited, stab_cnt = self.stability.apply_movement_and_stability(
            leaderboard_id=lb_id,
            raw_sorted_entries=top_raw,
            evaluation_cutoff=cutoff_utc,
        )

        status = (
            SnapshotStatus.INSUFFICIENT_DATA
            if not entries
            else (SnapshotStatus.DEGRADED if excluded and len(entries) < 2 else SnapshotStatus.READY)
        )
        snap = LeaderboardSnapshot(
            leaderboard_id=lb_id,
            category=category.value,
            entity_type="SECTOR",
            market=mkt,
            currency=ccy,
            timeframe=tf,
            top_n=top_n,
            evaluation_cutoff=cutoff_utc,
            status=status,
            methodology=f"{category.value} ranked by composite sector ranking_score desc, confidence desc, coverage desc, sector_id asc",
            calculation_version=self.policy.calculation_version,
            total_candidates=len(seen_ids),
            eligible_candidates=len(eligible_rows),
            excluded_candidates_count=len(excluded),
            avg_confidence=round(sum(e.evidence_confidence for e in entries) / len(entries), 2) if entries else 0.0,
            avg_coverage=round(sum(e.data_coverage for e in entries) / len(entries), 2) if entries else 0.0,
            entries=entries,
            entered_entities=entered,
            exited_entities=exited,
            excluded_candidates=excluded,
            data_classification=data_classification,
            entitlement_reference=entitlement_reference,
        )
        self._record_snapshot(snap, stab_cnt)
        return snap

    def build_all_market_overview(
        self,
        *,
        market_aggregations: list[MarketAggregationResult],
        company_snapshots: list[LeaderboardSnapshot],
        evaluation_cutoff: datetime,
        timeframe: str,
        top_n: int = 10,
    ) -> AllMarketOverviewResult:
        """Produce normalized cross-market overview preserving market identity & currency."""
        sections = [
            MarketOverviewSection(
                market=m.market,
                currency=m.currency,
                timeframe=m.timeframe,
                status=m.status.value,
                market_buying_strength=m.market_buying_strength,
                market_selling_strength=m.market_selling_strength,
                market_net_directional_bias=m.market_net_directional_bias,
                market_activity_intensity=m.market_activity_intensity,
                market_evidence_confidence=m.market_evidence_confidence,
                market_confirmation_strength=m.market_confirmation_strength,
                breadth_classification=m.breadth.breadth_classification.value,
                eligible_sector_count=m.eligible_sector_count,
                data_coverage=m.data_coverage,
                top_positive_sectors=[s.entity_key for s in m.top_positive_sectors],
                top_negative_sectors=[s.entity_key for s in m.top_negative_sectors],
                source_watermark=m.source_watermark,
            )
            for m in market_aggregations
            if m.data_classification != DataClassification.PERSONAL_RESTRICTED
        ]

        # Normalized comparable 0-100 ranking across shared market snapshots
        all_entries: list[LeaderboardEntry] = []
        seen: set[tuple[str, str]] = set()
        for snap in company_snapshots:
            if snap.data_classification == DataClassification.PERSONAL_RESTRICTED:
                continue
            for e in snap.entries:
                if (e.market, e.entity_id) in seen:
                    continue
                seen.add((e.market, e.entity_id))
                all_entries.append(e)

        all_entries.sort(
            key=lambda e: (-e.ranking_score, -e.evidence_confidence, -e.data_coverage, e.market, e.entity_id)
        )
        norm_top = [
            e.model_copy(update={"rank": idx, "raw_rank": idx})
            for idx, e in enumerate(all_entries[:top_n], start=1)
        ]

        return AllMarketOverviewResult(
            evaluation_cutoff=evaluation_cutoff,
            timeframe=timeframe,
            calculation_version=self.policy.calculation_version,
            market_sections=sections,
            normalized_top_companies=norm_top,
        )

    def _record_snapshot(self, snap: LeaderboardSnapshot, stab_cnt: int) -> None:
        self._latest_snapshots[snap.leaderboard_id] = snap
        self._history.setdefault(snap.leaderboard_id, deque(maxlen=MAX_HISTORY)).append(snap)
        self.metrics.snapshots_generated += 1
        if snap.status == SnapshotStatus.DEGRADED:
            self.metrics.degraded_snapshots += 1
        elif snap.status == SnapshotStatus.INSUFFICIENT_DATA:
            self.metrics.insufficient_data_snapshots += 1
        self.metrics.entries_ranked += len(snap.entries)
        self.metrics.entries_excluded += snap.excluded_candidates_count
        self.metrics.rank_movements_recorded += sum(
            1 for e in snap.entries if e.rank_movement not in (None, 0)
        )
        self.metrics.stabilized_rank_adjustments += stab_cnt
        if snap.data_classification == DataClassification.PERSONAL_RESTRICTED:
            self.metrics.personal_snapshots_count += 1
        else:
            self.metrics.shared_snapshots_count += 1

    def restore(self, snap: LeaderboardSnapshot) -> None:
        """Load a saved snapshot, including the ranks later snapshots are compared with."""
        lb_id = snap.leaderboard_id
        self._latest_snapshots[lb_id] = snap
        self._history.setdefault(lb_id, deque(maxlen=MAX_HISTORY)).append(snap)
        self.stability._previous_entries[lb_id] = {e.entity_id: e for e in snap.entries}
        self.stability._tenure[lb_id] = {
            e.entity_id: (
                e.first_appeared_at,
                snap.evaluation_cutoff - timedelta(seconds=e.time_at_current_rank_seconds),
                e.consecutive_appearances,
            )
            for e in snap.entries
        }

    def list_snapshots(self) -> list[LeaderboardSnapshot]:
        return list(self._latest_snapshots.values())

    def get_snapshot(self, leaderboard_id: str) -> LeaderboardSnapshot | None:
        return self._latest_snapshots.get(leaderboard_id)

    def get_snapshot_history(self, leaderboard_id: str) -> list[LeaderboardSnapshot]:
        return sorted(
            self._history.get(leaderboard_id, []),
            key=lambda s: s.evaluation_cutoff,
        )
