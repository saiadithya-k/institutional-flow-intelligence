"""Deterministic Growth calculators (YoY, Sequential Quarterly, and Annual CAGR)."""

from decimal import Decimal

from app.fundamental.calculators.base import (
    CalculatedMetric,
    MetricStatus,
    PeriodFactBundle,
    make_metric,
    safe_divide,
)
from app.fundamental.enums import PeriodType


def _growth_pct(
    curr_bundle: PeriodFactBundle,
    prev_bundle: PeriodFactBundle | None,
    *,
    metric_id: str,
    metric_name: str,
    aliases: tuple[str, ...],
    formula: str,
) -> CalculatedMetric:
    curr_f = curr_bundle.get(*aliases)
    prev_f = prev_bundle.get(*aliases) if prev_bundle else None
    if curr_f is None or prev_f is None:
        return make_metric(
            bundle=curr_bundle, metric_id=metric_id, metric_name=metric_name,
            category="GROWTH", value=None, unit="PERCENT",
            status=MetricStatus.UNAVAILABLE_MISSING_INPUTS,
            status_reason="Requires current and prior compatible period facts.",
            formula=formula, inputs=[curr_f, prev_f],
        )
    diff = curr_f.value - prev_f.value
    val, st, rsn = safe_divide(diff, prev_f.value, scale=Decimal("100"))
    return make_metric(
        bundle=curr_bundle, metric_id=metric_id, metric_name=metric_name,
        category="GROWTH", value=val, unit="PERCENT", status=st, status_reason=rsn,
        formula=formula, inputs=[curr_f, prev_f],
    )


def calculate_growth(
    curr: PeriodFactBundle,
    *,
    yoy_prior: PeriodFactBundle | None = None,
    seq_prior: PeriodFactBundle | None = None,
    annual_series: list[PeriodFactBundle] | None = None,
) -> list[CalculatedMetric]:
    results: list[CalculatedMetric] = [
        _growth_pct(
            curr, yoy_prior, metric_id="REVENUE_GROWTH", metric_name="Revenue Growth (YoY)",
            aliases=("REVENUE", "REVENUE_FROM_OPERATIONS"), formula="((Rev_t - Rev_t-1) / Rev_t-1) * 100",
        ),
        _growth_pct(
            curr, yoy_prior, metric_id="OPERATING_PROFIT_GROWTH", metric_name="Operating Profit Growth (YoY)",
            aliases=("OPERATING_PROFIT", "EBIT"), formula="((EBIT_t - EBIT_t-1) / EBIT_t-1) * 100",
        ),
        _growth_pct(
            curr, yoy_prior, metric_id="EBITDA_GROWTH", metric_name="EBITDA Growth (YoY)",
            aliases=("EBITDA",), formula="((EBITDA_t - EBITDA_t-1) / EBITDA_t-1) * 100",
        ),
        _growth_pct(
            curr, yoy_prior, metric_id="NET_PROFIT_GROWTH", metric_name="Net Profit Growth (YoY)",
            aliases=("NET_PROFIT", "PAT"), formula="((PAT_t - PAT_t-1) / PAT_t-1) * 100",
        ),
        _growth_pct(
            curr, yoy_prior, metric_id="EPS_GROWTH", metric_name="EPS Growth (YoY)",
            aliases=("EPS",), formula="((EPS_t - EPS_t-1) / EPS_t-1) * 100",
        ),
    ]

    if curr.period_type == PeriodType.QUARTERLY:
        results.append(_growth_pct(
            curr, yoy_prior, metric_id="YOY_QUARTERLY_REVENUE_GROWTH",
            metric_name="YoY Quarterly Revenue Growth",
            aliases=("REVENUE", "REVENUE_FROM_OPERATIONS"),
            formula="((Rev_q - Rev_q-4) / Rev_q-4) * 100",
        ))
        results.append(_growth_pct(
            curr, seq_prior, metric_id="SEQUENTIAL_QUARTERLY_REVENUE_GROWTH",
            metric_name="Sequential Quarterly Revenue Growth (QoQ)",
            aliases=("REVENUE", "REVENUE_FROM_OPERATIONS"),
            formula="((Rev_q - Rev_q-1) / Rev_q-1) * 100",
        ))

    if curr.period_type == PeriodType.ANNUAL and annual_series and len(annual_series) >= 2:
        first = annual_series[0]
        last = annual_series[-1]
        # Count calendar years, not filings, so a missing year does not inflate the rate.
        years = round((last.period_end - first.period_end).days / 365.25)
        f0 = first.get("REVENUE", "REVENUE_FROM_OPERATIONS")
        f1 = last.get("REVENUE", "REVENUE_FROM_OPERATIONS")
        if f0 is not None and f1 is not None and f0.value > 0 and f1.value > 0 and years >= 1:
            cagr = (Decimal(str((float(f1.value) / float(f0.value)) ** (1.0 / years))) - Decimal("1")) * Decimal("100")
            results.append(make_metric(
                bundle=last, metric_id="REVENUE_CAGR", metric_name=f"Revenue CAGR ({years}Y)",
                category="GROWTH", value=cagr, unit="PERCENT", status=MetricStatus.CALCULATED,
                formula="((Rev_end / Rev_start) ** (1 / N) - 1) * 100", inputs=[f0, f1],
            ))
        else:
            results.append(make_metric(
                bundle=last, metric_id="REVENUE_CAGR", metric_name="Revenue CAGR",
                category="GROWTH", value=None, unit="PERCENT",
                status=MetricStatus.UNAVAILABLE_MISSING_INPUTS,
                status_reason="Requires positive start/end annual revenues across >= 2 years.",
                formula="((Rev_end / Rev_start) ** (1 / N) - 1) * 100", inputs=[f0, f1],
            ))

    return results
