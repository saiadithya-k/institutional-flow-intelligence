"""Deterministic rule-based Financial Anomaly Detection (M3.2)."""

from decimal import Decimal

from app.fundamental.calculators.base import (
    AnomalySeverity,
    CalculatedMetric,
    FinancialAnomalyFlag,
    MetricStatus,
    PeriodFactBundle,
)


def _metric_map(metrics: list[CalculatedMetric]) -> dict[str, CalculatedMetric]:
    return {m.metric_id: m for m in metrics if m.status == MetricStatus.CALCULATED and m.value is not None}


def detect_financial_anomalies(
    *,
    curr: PeriodFactBundle,
    prior: PeriodFactBundle | None,
    curr_metrics: list[CalculatedMetric],
    prior_metrics: list[CalculatedMetric] | None = None,
    annual_metrics: list[CalculatedMetric] | None = None,
) -> list[FinancialAnomalyFlag]:
    """Generate deterministic investigation flags (never automatic fraud accusations)."""
    flags: list[FinancialAnomalyFlag] = []
    cm = _metric_map(curr_metrics)
    pm = _metric_map(prior_metrics or [])

    # 1. Revenue increasing while operating cash flow deteriorates
    rev_g = cm.get("REVENUE_GROWTH")
    cfo_c = curr.get("OPERATING_CASH_FLOW", "CFO")
    cfo_p = prior.get("OPERATING_CASH_FLOW", "CFO") if prior else None
    if rev_g and rev_g.value is not None and rev_g.value > Decimal("5") and cfo_c and cfo_p and cfo_c.value < cfo_p.value:
        flags.append(FinancialAnomalyFlag(
            rule_id="ANOM_REV_UP_CFO_DOWN",
            title="Revenue Growth Diverging from Operating Cash Flow",
            severity=AnomalySeverity.HIGH,
            category="EARNINGS_QUALITY",
            period_label=curr.period_label,
            accounting_scope=curr.accounting_scope,
            triggering_inputs={"revenue_growth_pct": str(rev_g.value), "cfo_curr": str(cfo_c.value), "cfo_prior": str(cfo_p.value)},
            explanation="Revenue increased >5% YoY while Operating Cash Flow declined versus the prior compatible period.",
        ))

    # 2. Profit increasing while receivables grow disproportionately
    pat_g = cm.get("NET_PROFIT_GROWTH")
    rec_gap = cm.get("RECEIVABLES_VS_REVENUE_GROWTH_GAP")
    if pat_g and pat_g.value is not None and pat_g.value > 0 and rec_gap and rec_gap.value is not None and rec_gap.value > Decimal("15"):
        flags.append(FinancialAnomalyFlag(
            rule_id="ANOM_PAT_UP_RECEIVABLES_SURGE",
            title="Profit Growth Accompanied by Disproportionate Receivables Expansion",
            severity=AnomalySeverity.HIGH,
            category="EARNINGS_QUALITY",
            period_label=curr.period_label,
            accounting_scope=curr.accounting_scope,
            triggering_inputs={"pat_growth_pct": str(pat_g.value), "receivables_vs_revenue_gap_pp": str(rec_gap.value)},
            explanation="Trade receivables grew >15 percentage points faster than revenue while net profit increased.",
        ))

    # 3. Debt increasing while interest coverage falls
    debt_c = cm.get("TOTAL_DEBT")
    debt_p = pm.get("TOTAL_DEBT")
    icr_c = cm.get("INTEREST_COVERAGE")
    icr_p = pm.get("INTEREST_COVERAGE")
    if (
        debt_c and debt_p and debt_c.value is not None and debt_p.value is not None and debt_c.value > debt_p.value
        and icr_c and icr_p and icr_c.value is not None and icr_p.value is not None and icr_c.value < icr_p.value
    ):
        flags.append(FinancialAnomalyFlag(
            rule_id="ANOM_DEBT_UP_ICR_DOWN",
            title="Rising Debt with Falling Interest Coverage",
            severity=AnomalySeverity.WARNING,
            category="LEVERAGE",
            period_label=curr.period_label,
            accounting_scope=curr.accounting_scope,
            triggering_inputs={
                "debt_curr": str(debt_c.value), "debt_prior": str(debt_p.value),
                "icr_curr": str(icr_c.value), "icr_prior": str(icr_p.value),
            },
            explanation="Total debt increased while interest coverage ratio weakened compared to prior period.",
        ))

    # 4. Inventory increasing faster than revenue
    inv_gap = cm.get("INVENTORY_VS_REVENUE_GROWTH_GAP")
    if inv_gap and inv_gap.value is not None and inv_gap.value > Decimal("15"):
        flags.append(FinancialAnomalyFlag(
            rule_id="ANOM_INVENTORY_OUTPACING_REV",
            title="Inventory Accumulation Outpacing Revenue Growth",
            severity=AnomalySeverity.WARNING,
            category="EFFICIENCY",
            period_label=curr.period_label,
            accounting_scope=curr.accounting_scope,
            triggering_inputs={"inventory_vs_revenue_gap_pp": str(inv_gap.value)},
            explanation="Inventory expanded >15 percentage points faster than revenue.",
        ))

    # 5. Persistent negative free cash flow (>= 2 consecutive periods)
    neg_fcf = cm.get("CONSECUTIVE_NEGATIVE_FCF_COUNT")
    if neg_fcf and neg_fcf.value is not None and neg_fcf.value >= Decimal("2"):
        flags.append(FinancialAnomalyFlag(
            rule_id="ANOM_PERSISTENT_NEG_FCF",
            title="Persistent Negative Free Cash Flow",
            severity=AnomalySeverity.HIGH,
            category="CASH_FLOW",
            period_label=curr.period_label,
            accounting_scope=curr.accounting_scope,
            triggering_inputs={"consecutive_negative_fcf_periods": int(neg_fcf.value)},
            explanation=f"Free cash flow has remained negative for {int(neg_fcf.value)} consecutive periods.",
        ))

    # 6. Material deterioration in operating margins (>= 300 bps drop)
    opm_c = cm.get("OPERATING_PROFIT_MARGIN")
    opm_p = pm.get("OPERATING_PROFIT_MARGIN")
    if opm_c and opm_p and opm_c.value is not None and opm_p.value is not None and (opm_p.value - opm_c.value) >= Decimal("3"):
        flags.append(FinancialAnomalyFlag(
            rule_id="ANOM_OPERATING_MARGIN_COMPRESSION",
            title="Material Operating Margin Deterioration",
            severity=AnomalySeverity.WARNING,
            category="PROFITABILITY",
            period_label=curr.period_label,
            accounting_scope=curr.accounting_scope,
            triggering_inputs={"opm_curr_pct": str(opm_c.value), "opm_prior_pct": str(opm_p.value)},
            explanation="Operating profit margin compressed by >= 3.0 percentage points versus the prior period.",
        ))

    # 7. Significant difference between quarterly and annual revenue growth trends (> 15 pp)
    if annual_metrics:
        am = _metric_map(annual_metrics)
        q_rev_g = cm.get("YOY_QUARTERLY_REVENUE_GROWTH") or cm.get("REVENUE_GROWTH")
        a_rev_g = am.get("REVENUE_GROWTH")
        if (
            q_rev_g and a_rev_g and q_rev_g.value is not None and a_rev_g.value is not None
            and abs(q_rev_g.value - a_rev_g.value) > Decimal("15")
        ):
            flags.append(FinancialAnomalyFlag(
                rule_id="ANOM_QTR_VS_ANNUAL_DIVERGENCE",
                title="Quarterly vs Annual Growth Trend Divergence",
                severity=AnomalySeverity.INFO,
                category="GROWTH",
                period_label=curr.period_label,
                accounting_scope=curr.accounting_scope,
                triggering_inputs={"quarterly_rev_growth_pct": str(q_rev_g.value), "annual_rev_growth_pct": str(a_rev_g.value)},
                explanation="Latest quarterly YoY revenue growth diverges by >15 percentage points from annual revenue growth.",
            ))

    return flags
