"""Rank movement tracking and anti-noise stabilization (without hiding raw ranks)."""

from datetime import datetime, timezone

from app.market_data.leaderboards.enums import MovementStatus
from app.market_data.leaderboards.schemas import LeaderboardEntry, RankingPolicy


class RankStabilityTracker:
    """Tracks prior leaderboard snapshots to compute rank movement and hysteresis."""

    def __init__(self, policy: RankingPolicy) -> None:
        self.policy = policy
        # leaderboard_id -> {entity_id: LeaderboardEntry}
        self._previous_entries: dict[str, dict[str, LeaderboardEntry]] = {}
        # leaderboard_id -> {entity_id: (first_appeared_at, rank_entered_at, consec)}
        self._tenure: dict[str, dict[str, tuple[datetime, datetime, int]]] = {}

    def apply_movement_and_stability(
        self,
        *,
        leaderboard_id: str,
        raw_sorted_entries: list[LeaderboardEntry],
        evaluation_cutoff: datetime,
    ) -> tuple[list[LeaderboardEntry], list[str], list[str], int]:
        """Compute movement, apply optional rank hysteresis, and return (entries, entered, exited, stabilized_count)."""
        cutoff_utc = (
            evaluation_cutoff
            if evaluation_cutoff.tzinfo is not None
            else evaluation_cutoff.replace(tzinfo=timezone.utc)
        )
        prev_map = self._previous_entries.get(leaderboard_id, {})
        tenure_map = self._tenure.setdefault(leaderboard_id, {})

        current_ids = {e.entity_id for e in raw_sorted_entries}
        prev_ids = set(prev_map.keys())
        entered = sorted(current_ids - prev_ids)
        exited = sorted(prev_ids - current_ids)

        updated: list[LeaderboardEntry] = []
        stabilized_count = 0

        for idx, entry in enumerate(raw_sorted_entries, start=1):
            prev = prev_map.get(entry.entity_id)
            if prev is None:
                first_at = cutoff_utc
                rank_at = cutoff_utc
                consec = 1
                prev_rank = None
                rank_mov = None
                mov_status = MovementStatus.NEW_ENTRY if prev_map else MovementStatus.UNKNOWN
                score_chg = None
                conf_chg = None
                final_rank = idx
                stabilized = False
                stab_reason = None
            else:
                t_first, t_rank_at, t_consec = tenure_map.get(
                    entry.entity_id, (prev.first_appeared_at, cutoff_utc, prev.consecutive_appearances)
                )
                first_at = t_first
                consec = t_consec + 1
                prev_rank = prev.rank
                score_chg = round(entry.ranking_score - prev.ranking_score, 2)
                conf_chg = (
                    round(entry.confirmation_strength - prev.confirmation_strength, 2)
                    if entry.confirmation_strength is not None and prev.confirmation_strength is not None
                    else None
                )

                # Anti-noise hysteresis: keep previous rank if score delta & rank delta are below thresholds
                raw_diff = abs(idx - prev_rank)
                if (
                    abs(score_chg) < self.policy.min_score_change_threshold
                    and 0 < raw_diff <= self.policy.min_rank_change_threshold
                ):
                    final_rank = prev_rank
                    stabilized = True
                    stab_reason = (
                        f"Stabilized at rank {prev_rank} (raw_rank={idx}) because "
                        f"|score_change|={abs(score_chg):.2f} < {self.policy.min_score_change_threshold}"
                    )
                    stabilized_count += 1
                else:
                    final_rank = idx
                    stabilized = False
                    stab_reason = None

                rank_mov = prev_rank - final_rank  # positive = moved up (e.g. 5 -> 2 = +3)
                if rank_mov > 0:
                    mov_status = MovementStatus.MOVED_UP
                    rank_at = cutoff_utc
                elif rank_mov < 0:
                    mov_status = MovementStatus.MOVED_DOWN
                    rank_at = cutoff_utc
                else:
                    mov_status = MovementStatus.UNCHANGED
                    rank_at = t_rank_at

            time_at_rank = max(0.0, (cutoff_utc - rank_at).total_seconds())
            tenure_map[entry.entity_id] = (first_at, rank_at, consec)

            updated.append(
                entry.model_copy(
                    update={
                        "rank": final_rank,
                        "raw_rank": idx,
                        "previous_rank": prev_rank,
                        "rank_movement": rank_mov,
                        "movement_status": mov_status,
                        "first_appeared_at": first_at,
                        "time_at_current_rank_seconds": time_at_rank,
                        "consecutive_appearances": consec,
                        "score_change": score_chg,
                        "confirmation_strength_change": conf_chg,
                        "stabilized": stabilized,
                        "stabilization_reason": stab_reason,
                    }
                )
            )

        self._previous_entries[leaderboard_id] = {e.entity_id: e for e in updated}
        return updated, entered, exited, stabilized_count
