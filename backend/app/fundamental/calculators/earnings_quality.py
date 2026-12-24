"""Deterministic Earnings Quality calculators (M3.2)."""

from decimal import Decimal

from app.fundamental.calculators.base import (
    CalculatedMetric,
    MetricStatus,
    PeriodFactBundle,
    make_metric,
    safe_divide,
)


def calculate_earnings_quality(
    curr: PeriodFactBundle,
    *,
    prior: PeriodFactBundle | None = None,
    historical_series: list[PeriodFactBundle] | None = None,
) -> list[CalculatedMetric]:
    rev_c = curr.get("REVENUE", "REVENUE_FROM_OPERATIONS")
    pat_c = curr.get("NET_PROFIT", "PAT")
    cfo_c = curr.get("OPERATING_CASH_FLOW", "CFO")
    rec_c = curr.get("TRADE_RECEIVABLES")
    inv_c = curr.get("INVENTORY")
    ca_c = curr.get("CURRENT_ASSETS")
    cl_c = curr.get("CURRENT_LIABILITIES")

    results: list[CalculatedMetric] = []

    # 1. Profit growth vs CFO growth gap
    pat_p = prior.get("NET_PROFIT", "PAT") if prior else None
    cfo_p = prior.get("OPERATING_CASH_FLOW", "CFO") if prior else None
    pat_g, pat_st, _ = safe_divide(
        (pat_c.value - pat_p.value) if (pat_c and pat_p) else None,
        pat_p.value if pat_p else None,
        scale=Decimal("100"),
    )
    cfo_g, cfo_st, _ = safe_divide(
        (cfo_c.value - cfo_p.value) if (cfo_c and cfo_p) else None,
        cfo_p.value if cfo_p else None,
        scale=Decimal("100"),
    )
    gap_v = (pat_g - cfo_g) if (pat_g is not None and cfo_g is not None) else None
    results.append(make_metric(
        bundle=curr, metric_id="PROFIT_VS_CFO_GROWTH_GAP",
        metric_name="PAT Growth minus CFO Growth", category="EARNINGS_QUALITY",
        value=gap_v, unit="PERCENT_POINTS",
        status=MetricStatus.CALCULATED if gap_v is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS,
        status_reason=None if gap_v is not None else "Requires positive prior PAT and CFO.",
        formula="PAT Growth (%) - CFO Growth (%)", inputs=[pat_c, pat_p, cfo_c, cfo_p],
    ))

    # 2. Receivables growth vs Revenue growth gap
    rev_p = prior.get("REVENUE", "REVENUE_FROM_OPERATIONS") if prior else None
    rec_p = prior.get("TRADE_RECEIVABLES") if prior else None
    rev_g, _, _ = safe_divide(
        (rev_c.value - rev_p.value) if (rev_c and rev_p) else None,
        rev_p.value if rev_p else None,
        scale=Decimal("100"),
    )
    rec_g, _, _ = safe_divide(
        (rec_c.value - rec_p.value) if (rec_c and rec_p) else None,
        rec_p.value if rec_p else None,
        scale=Decimal("100"),
    )
    rec_gap = (rec_g - rev_g) if (rec_g is not None and rev_g is not None) else None
    results.append(make_metric(
        bundle=curr, metric_id="RECEIVABLES_VS_REVENUE_GROWTH_GAP",
        metric_name="Receivables Growth minus Revenue Growth", category="EARNINGS_QUALITY",
        value=rec_gap, unit="PERCENT_POINTS",
        status=MetricStatus.CALCULATED if rec_gap is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS,
        status_reason=None if rec_gap is not None else "Requires prior/current Receivables and Revenue.",
        formula="Receivables Growth (%) - Revenue Growth (%)", inputs=[rec_c, rec_p, rev_c, rev_p],
    ))

    # 3. Inventory growth vs Revenue growth gap
    inv_p = prior.get("INVENTORY") if prior else None
    inv_g, _, _ = safe_divide(
        (inv_c.value - inv_p.value) if (inv_c and inv_p) else None,
        inv_p.value if inv_p else None,
        scale=Decimal("100"),
    )
    inv_gap = (inv_g - rev_g) if (inv_g is not None and rev_g is not None) else None
    results.append(make_metric(
        bundle=curr, metric_id="INVENTORY_VS_REVENUE_GROWTH_GAP",
        metric_name="Inventory Growth minus Revenue Growth", category="EARNINGS_QUALITY",
        value=inv_gap, unit="PERCENT_POINTS",
        status=MetricStatus.CALCULATED if inv_gap is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS,
        status_reason=None if inv_gap is not None else "Requires prior/current Inventory and Revenue.",
        formula="Inventory Growth (%) - Revenue Growth (%)", inputs=[inv_c, inv_p, rev_c, rev_p],
    ))

    # 4. Consecutive negative FCF count across historical series
    neg_fcf_count = 0
    if historical_series:
        for b in reversed(historical_series):
            b_cfo = b.get("OPERATING_CASH_FLOW", "CFO")
            b_capex = b.get("CAPEX")
            if b_cfo is not None and b_capex is not None and (b_cfo.value - abs(b_capex.value)) < 0:
                neg_fcf_count += 1
            else:
                break
    results.append(make_metric(
        bundle=curr, metric_id="CONSECUTIVE_NEGATIVE_FCF_COUNT",
        metric_name="Consecutive Negative FCF Periods", category="EARNINGS_QUALITY",
        value=Decimal(neg_fcf_count), unit="COUNT", status=MetricStatus.CALCULATED,
        formula="Count of trailing consecutive periods with FCF < 0", inputs=[cfo_c],
    ))

    # 5. Working capital deterioration (% change in NWC / Revenue)
    nwc_c = (ca_c.value - cl_c.value) if (ca_c and cl_c) else None
    ca_p = prior.get("CURRENT_ASSETS") if prior else None
    cl_p = prior.get("CURRENT_LIABILITIES") if prior else None
    nwc_p = (ca_p.value - cl_p.value) if (ca_p and cl_p) else None
    wc_det, wc_st, wc_rsn = safe_divide(
        (nwc_c - nwc_p) if (nwc_c is not None and nwc_p is not None) else None,
        nwc_p,
        scale=Decimal("100"),
    )
    results.append(make_metric(
        bundle=curr, metric_id="WORKING_CAPITAL_CHANGE_PCT",
        metric_name="Net Working Capital Change (%)", category="EARNINGS_QUALITY",
        value=wc_det, unit="PERCENT", status=wc_st, status_reason=wc_rsn,
        formula="((NWC_t - NWC_t-1) / NWC_t-1) * 100", inputs=[ca_c, cl_c, ca_p, cl_p],
    ))

    return results
