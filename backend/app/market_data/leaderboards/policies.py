"""Deterministic eligibility gates, ranking formulas, and tie-break rules for M2.3.7."""

from datetime import datetime, timezone

from app.market_data.aggregation.classification import UNCLASSIFIED_SECTOR_ID
from app.market_data.aggregation.enums import AggregationStatus, BreadthClassification
from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConfirmationLifecycleStatus,
)
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow_scoring.enums import ScoreStatus
from app.market_data.leaderboards.enums import (
    CompanyLeaderboardCategory,
    SectorLeaderboardCategory,
)
from app.market_data.leaderboards.schemas import (
    CompanyRankingCandidate,
    ExcludedLeaderboardCandidate,
    RankingPolicy,
    SectorRankingCandidate,
)


def _to_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def evaluate_company_eligibility(
    *,
    candidate: CompanyRankingCandidate,
    category: CompanyLeaderboardCategory,
    policy: RankingPolicy,
    evaluation_cutoff: datetime,
) -> tuple[bool, str | None]:
    """Fail-closed eligibility check for a company ranking candidate."""
    sc = candidate.score
    cutoff_utc = _to_utc(evaluation_cutoff)

    cap = get_provider_trade_capability(sc.provider_code)
    if (cap is not None and not cap.trade_level_supported) or sc.score_status == ScoreStatus.UNSUPPORTED_PROVIDER:
        return False, "UNSUPPORTED_PROVIDER"
    if _to_utc(sc.window_end) > cutoff_utc:
        return False, "FUTURE_LOOKAHEAD"
    if sc.score_status in (
        ScoreStatus.INVALID,
        ScoreStatus.STALE,
        ScoreStatus.REBUILDING,
        ScoreStatus.INSUFFICIENT_DATA,
    ):
        return False, f"SCORE_{sc.score_status.value}"
    if sc.data_coverage < policy.min_data_coverage:
        return False, "INSUFFICIENT_DATA_COVERAGE"

    if category != CompanyLeaderboardCategory.HIGH_ACTIVITY_LOW_CONFIDENCE:
        if sc.evidence_confidence < policy.min_evidence_confidence:
            return False, "INSUFFICIENT_EVIDENCE_CONFIDENCE"

    conf = candidate.confirmation
    if conf is not None:
        if conf.eligible_timeframe_count < policy.min_eligible_timeframes:
            return False, "INSUFFICIENT_ELIGIBLE_TIMEFRAMES"
        if conf.lifecycle_status not in policy.permitted_lifecycle_states:
            return False, f"LIFECYCLE_{conf.lifecycle_status.value}_EXCLUDED"

    # Category-specific eligibility gates
    if category == CompanyLeaderboardCategory.TOP_BUYING:
        if sc.net_directional_bias <= 0.0:
            return False, "NOT_NET_BUYING"
    elif category == CompanyLeaderboardCategory.TOP_SELLING:
        if sc.net_directional_bias >= 0.0:
            return False, "NOT_NET_SELLING"
    elif category == CompanyLeaderboardCategory.STRONGEST_CONFIRMATION:
        if conf is None or conf.overall_confirmation_strength < max(40.0, policy.min_confirmation_strength):
            return False, "INSUFFICIENT_CONFIRMATION_STRENGTH"
    elif category == CompanyLeaderboardCategory.STRENGTHENING:
        is_str = (
            (conf is not None and conf.lifecycle_status == ConfirmationLifecycleStatus.STRENGTHENING)
            or (sc.net_bias_change is not None and sc.net_bias_change > 0.0)
        )
        if not is_str:
            return False, "NOT_STRENGTHENING"
    elif category == CompanyLeaderboardCategory.WEAKENING:
        is_weak = (
            (conf is not None and conf.lifecycle_status == ConfirmationLifecycleStatus.WEAKENING)
            or (sc.net_bias_change is not None and sc.net_bias_change < 0.0)
        )
        if not is_weak:
            return False, "NOT_WEAKENING"
    elif category == CompanyLeaderboardCategory.CONFLICTED:
        is_conf = (
            (conf is not None and (conf.confirmation_category == ConfirmationCategory.MIXED_OR_CONFLICTED or bool(conf.conflicts)))
            or (sc.buying_strength >= 55.0 and sc.selling_strength >= 55.0)
        )
        if not is_conf:
            return False, "NOT_CONFLICTED"
    elif category == CompanyLeaderboardCategory.HIGH_ACTIVITY_LOW_CONFIDENCE:
        if not (sc.activity_intensity >= policy.high_activity_threshold and sc.evidence_confidence < policy.low_confidence_ceiling):
            return False, "NOT_HIGH_ACTIVITY_LOW_CONFIDENCE"

    return True, None


def compute_company_ranking_score(
    *,
    candidate: CompanyRankingCandidate,
    category: CompanyLeaderboardCategory,
) -> float:
    """Compute documented composite ranking_score (0-100) while preserving raw M2.3.4/M2.3.5 scores."""
    sc = candidate.score
    conf_str = candidate.confirmation.overall_confirmation_strength if candidate.confirmation else 0.0
    conf_factor = sc.evidence_confidence / 100.0

    if category == CompanyLeaderboardCategory.TOP_BUYING:
        raw = 0.65 * sc.buying_strength + 0.20 * conf_str + 0.15 * sc.evidence_confidence
    elif category == CompanyLeaderboardCategory.TOP_SELLING:
        raw = 0.65 * sc.selling_strength + 0.20 * conf_str + 0.15 * sc.evidence_confidence
    elif category == CompanyLeaderboardCategory.TOP_ACTIVITY:
        raw = 0.80 * sc.activity_intensity + 0.20 * sc.evidence_confidence
    elif category == CompanyLeaderboardCategory.STRONGEST_CONFIRMATION:
        raw = 0.70 * conf_str + 0.30 * sc.evidence_confidence
    elif category == CompanyLeaderboardCategory.STRENGTHENING:
        delta = max(0.0, sc.net_bias_change or 0.0)
        raw = 0.45 * abs(sc.net_directional_bias) + 0.35 * min(100.0, delta * 2.0) + 0.20 * sc.evidence_confidence
    elif category == CompanyLeaderboardCategory.WEAKENING:
        delta = abs(min(0.0, sc.net_bias_change or 0.0))
        raw = 0.40 * min(100.0, delta * 2.0) + 0.30 * conf_str + 0.30 * sc.evidence_confidence
    elif category == CompanyLeaderboardCategory.CONFLICTED:
        raw = 0.50 * min(sc.buying_strength, sc.selling_strength) + 0.50 * sc.activity_intensity
    elif category == CompanyLeaderboardCategory.HIGH_ACTIVITY_LOW_CONFIDENCE:
        raw = 0.70 * sc.activity_intensity + 0.30 * (100.0 - sc.evidence_confidence)
    else:
        raw = sc.activity_intensity * conf_factor

    return round(max(0.0, min(100.0, raw)), 2)


def evaluate_sector_eligibility(
    *,
    candidate: SectorRankingCandidate,
    category: SectorLeaderboardCategory,
    policy: RankingPolicy,
    evaluation_cutoff: datetime,
) -> tuple[bool, str | None]:
    """Fail-closed eligibility check for a sector ranking candidate."""
    sec = candidate.sector
    cutoff_utc = _to_utc(evaluation_cutoff)

    if sec.sector_id == UNCLASSIFIED_SECTOR_ID:
        return False, "UNCLASSIFIED_SECTOR_EXCLUDED"
    if _to_utc(sec.evaluation_cutoff) > cutoff_utc:
        return False, "FUTURE_LOOKAHEAD"
    if sec.status in (
        AggregationStatus.INVALID,
        AggregationStatus.UNSUPPORTED_PROVIDER,
        AggregationStatus.INSUFFICIENT_DATA,
    ):
        return False, f"SECTOR_{sec.status.value}"
    if sec.eligible_company_count <= 0 or sec.eligible_company_coverage * 100.0 < policy.min_data_coverage:
        return False, "INSUFFICIENT_SECTOR_COVERAGE"
    if sec.sector_evidence_confidence < policy.min_evidence_confidence:
        return False, "INSUFFICIENT_SECTOR_CONFIDENCE"

    if category == SectorLeaderboardCategory.TOP_BUYING_SECTORS and sec.sector_net_directional_bias <= 0.0:
        return False, "NOT_NET_BUYING_SECTOR"
    if category == SectorLeaderboardCategory.TOP_SELLING_SECTORS and sec.sector_net_directional_bias >= 0.0:
        return False, "NOT_NET_SELLING_SECTOR"
    if category == SectorLeaderboardCategory.BROADEST_BUYING_PARTICIPATION:
        if sec.breadth.positive_ratio <= 0.0 or sec.breadth.breadth_classification == BreadthClassification.BROAD_SELLING:
            return False, "NO_BUYING_BREADTH"
    if category == SectorLeaderboardCategory.BROADEST_SELLING_PARTICIPATION:
        if sec.breadth.negative_ratio <= 0.0 or sec.breadth.breadth_classification == BreadthClassification.BROAD_BUYING:
            return False, "NO_SELLING_BREADTH"
    if category == SectorLeaderboardCategory.SECTOR_VS_MARKET_CONFLICT:
        if candidate.market_net_bias is None:
            return False, "MISSING_MARKET_CONTEXT"
        # Conflict if sector and market have opposing directional signs above 15.0
        if not (
            (sec.sector_net_directional_bias >= 15.0 and candidate.market_net_bias <= -15.0)
            or (sec.sector_net_directional_bias <= -15.0 and candidate.market_net_bias >= 15.0)
        ):
            return False, "NO_SECTOR_MARKET_CONFLICT"

    return True, None


def compute_sector_ranking_score(
    *,
    candidate: SectorRankingCandidate,
    category: SectorLeaderboardCategory,
) -> float:
    """Compute documented composite sector ranking_score (0-100)."""
    sec = candidate.sector
    if category == SectorLeaderboardCategory.TOP_BUYING_SECTORS:
        raw = 0.60 * sec.sector_buying_strength + 0.25 * (sec.breadth.positive_ratio * 100.0) + 0.15 * sec.sector_evidence_confidence
    elif category == SectorLeaderboardCategory.TOP_SELLING_SECTORS:
        raw = 0.60 * sec.sector_selling_strength + 0.25 * (sec.breadth.negative_ratio * 100.0) + 0.15 * sec.sector_evidence_confidence
    elif category == SectorLeaderboardCategory.TOP_ACTIVITY_SECTORS:
        raw = 0.75 * sec.sector_activity_intensity + 0.25 * sec.sector_evidence_confidence
    elif category == SectorLeaderboardCategory.BROADEST_BUYING_PARTICIPATION:
        raw = 0.65 * (sec.breadth.positive_ratio * 100.0) + 0.20 * sec.sector_buying_strength + 0.15 * (100.0 - sec.concentration.concentration_score)
    elif category == SectorLeaderboardCategory.BROADEST_SELLING_PARTICIPATION:
        raw = 0.65 * (sec.breadth.negative_ratio * 100.0) + 0.20 * sec.sector_selling_strength + 0.15 * (100.0 - sec.concentration.concentration_score)
    elif category == SectorLeaderboardCategory.STRONGEST_SECTOR_CONFIRMATION:
        raw = 0.70 * sec.sector_confirmation_strength + 0.30 * sec.sector_evidence_confidence
    elif category == SectorLeaderboardCategory.SECTOR_VS_MARKET_CONFLICT:
        mkt_b = candidate.market_net_bias or 0.0
        raw = 0.50 * min(100.0, abs(sec.sector_net_directional_bias - mkt_b) * 0.5) + 0.50 * sec.sector_evidence_confidence
    else:
        raw = sec.sector_activity_intensity
    return round(max(0.0, min(100.0, raw)), 2)
