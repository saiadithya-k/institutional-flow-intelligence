"""Output comparison and validation between original and replayed intelligence."""

from typing import Any
from uuid import UUID

from app.market_data.replay.enums import ComparisonOutcome
from app.market_data.replay.schemas import ComparisonDiffItem, ReplayComparisonReport


COMPARED_METRICS = (
    "flow_strength_score",
    "buying_strength",
    "selling_strength",
    "activity_intensity",
    "evidence_confidence",
    "mtf_confirmation",
    "sector_aggregation",
    "market_aggregation",
    "leaderboard_rank",
    "signal_category",
    "signal_severity",
    "source_watermark",
    "data_coverage",
    "quality_score",
)


def compare_replay_outputs(
    *,
    replay_id: UUID,
    original_outputs: dict[str, Any],
    replayed_outputs: dict[str, Any],
    tolerance: float = 1e-4,
    non_reproducible_keys: set[str] | None = None,
    version_changed: bool = False,
    input_corrected: bool = False,
) -> ReplayComparisonReport:
    """Compare original vs replayed outputs without mutating either record."""
    non_repro = non_reproducible_keys or set()
    all_keys = sorted(set(original_outputs.keys()) | set(replayed_outputs.keys()))
    report = ReplayComparisonReport(replay_id=replay_id, tolerance=tolerance)

    reasons: list[str] = []
    if version_changed:
        reasons.append("calculation_version_changed")
    if input_corrected:
        reasons.append("input_data_corrected")

    for key in all_keys:
        in_orig = key in original_outputs
        in_rep = key in replayed_outputs

        if key in non_repro:
            report.non_reproducible_stages += 1
            report.items.append(
                ComparisonDiffItem(
                    metric_name=key,
                    original_value=original_outputs.get(key),
                    replayed_value=replayed_outputs.get(key),
                    outcome=ComparisonOutcome.NON_REPRODUCIBLE,
                    explanation="Historical calculation version unavailable for exact reproduction.",
                )
            )
            continue

        if in_orig and not in_rep:
            report.missing_outputs += 1
            report.items.append(
                ComparisonDiffItem(
                    metric_name=key,
                    original_value=original_outputs[key],
                    replayed_value=None,
                    outcome=ComparisonOutcome.MISSING_OUTPUT,
                    explanation="Metric present in original output but absent in replayed output.",
                )
            )
            continue

        if not in_orig and in_rep:
            report.additional_outputs += 1
            report.items.append(
                ComparisonDiffItem(
                    metric_name=key,
                    original_value=None,
                    replayed_value=replayed_outputs[key],
                    outcome=ComparisonOutcome.ADDITIONAL_OUTPUT,
                    explanation="Metric newly produced during replay.",
                )
            )
            continue

        orig_val = original_outputs[key]
        rep_val = replayed_outputs[key]

        if orig_val == rep_val:
            report.exact_matches += 1
            report.items.append(
                ComparisonDiffItem(
                    metric_name=key,
                    original_value=orig_val,
                    replayed_value=rep_val,
                    outcome=ComparisonOutcome.EXACT_MATCH,
                    delta=0.0 if isinstance(orig_val, (int, float)) else None,
                    explanation="Exact match.",
                )
            )
            continue

        if isinstance(orig_val, (int, float)) and isinstance(rep_val, (int, float)):
            diff = abs(float(rep_val) - float(orig_val))
            if diff <= tolerance:
                report.numerically_equivalent += 1
                report.items.append(
                    ComparisonDiffItem(
                        metric_name=key,
                        original_value=orig_val,
                        replayed_value=rep_val,
                        outcome=ComparisonOutcome.NUMERICALLY_EQUIVALENT,
                        delta=diff,
                        explanation=f"Within numeric tolerance ({tolerance}).",
                    )
                )
                continue
            report.differences += 1
            exp = "Numeric difference exceeds tolerance"
            if reasons:
                exp = f"{exp} ({', '.join(reasons)})"
            report.items.append(
                ComparisonDiffItem(
                    metric_name=key,
                    original_value=orig_val,
                    replayed_value=rep_val,
                    outcome=ComparisonOutcome.DIFFERENT,
                    delta=float(rep_val) - float(orig_val),
                    explanation=f"{exp}.",
                )
            )
            continue

        report.differences += 1
        exp = "Value mismatch"
        if reasons:
            exp = f"{exp} ({', '.join(reasons)})"
        report.items.append(
            ComparisonDiffItem(
                metric_name=key,
                original_value=orig_val,
                replayed_value=rep_val,
                outcome=ComparisonOutcome.DIFFERENT,
                explanation=f"{exp}.",
            )
        )

    report.summary_explanation = (
        f"exact={report.exact_matches}, equiv={report.numerically_equivalent}, "
        f"diff={report.differences}, missing={report.missing_outputs}, "
        f"additional={report.additional_outputs}, non_repro={report.non_reproducible_stages}"
    )
    return report
