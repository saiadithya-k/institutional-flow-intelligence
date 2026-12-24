"""Deterministic, neutral explanations for M2.3.7 leaderboard entries."""

from app.market_data.leaderboards.enums import (
    CompanyLeaderboardCategory,
    MovementStatus,
    SectorLeaderboardCategory,
)


def build_company_entry_explanation(
    *,
    category: CompanyLeaderboardCategory,
    entity_id: str,
    buying: float,
    selling: float,
    activity: float,
    confidence: float,
    conf_strength: float | None,
    conflict_flags: list[str],
    movement_status: MovementStatus = MovementStatus.UNKNOWN,
    rank_movement: int | None = None,
) -> str:
    if category == CompanyLeaderboardCategory.TOP_BUYING:
        base = f"{entity_id}: Strong inferred buying activity ({buying:.1f}/100) with evidence confidence {confidence:.1f}/100."
    elif category == CompanyLeaderboardCategory.TOP_SELLING:
        base = f"{entity_id}: Strong inferred selling activity ({selling:.1f}/100) with evidence confidence {confidence:.1f}/100."
    elif category == CompanyLeaderboardCategory.HIGH_ACTIVITY_LOW_CONFIDENCE:
        base = f"{entity_id}: High market activity ({activity:.1f}/100) with low evidence confidence ({confidence:.1f}/100)."
    elif category == CompanyLeaderboardCategory.CONFLICTED:
        base = f"{entity_id}: Conflicting directional flow signals ({', '.join(conflict_flags) or 'dual-sided pressure'})."
    else:
        base = (
            f"{entity_id} ({category.value}): buying={buying:.1f}, selling={selling:.1f}, "
            f"activity={activity:.1f}, confidence={confidence:.1f}/100."
        )
    if conf_strength is not None:
        base += f" Multi-timeframe confirmation={conf_strength:.1f}/100."
    if movement_status == MovementStatus.MOVED_UP and rank_movement:
        base += f" Rank improved by +{rank_movement}."
    elif movement_status == MovementStatus.MOVED_DOWN and rank_movement:
        base += f" Rank declined by {rank_movement}."
    return base


def build_sector_entry_explanation(
    *,
    category: SectorLeaderboardCategory,
    sector_name: str,
    buying: float,
    selling: float,
    breadth_cls: str,
    concentration: float,
    confidence: float,
) -> str:
    return (
        f"Sector '{sector_name}' ({category.value}): inferred buying={buying:.1f}, "
        f"inferred selling={selling:.1f}, breadth={breadth_cls}, "
        f"concentration={concentration:.1f}/100, confidence={confidence:.1f}/100."
    )
