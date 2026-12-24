"""Deterministic Profitability calculators (M3.2)."""

from decimal import Decimal

from app.fundamental.calculators.base import (
    CalculatedMetric,
    MetricStatus,
    PeriodFactBundle,
    make_metric,
    safe_divide,
)


def calculate_profitability(bundle: PeriodFactBundle) -> list[CalculatedMetric]:
    rev = bundle.get("REVENUE", "REVENUE_FROM_OPERATIONS")
    gp = bundle.get("GROSS_PROFIT")
    cogs = bundle.get("COST_OF_GOODS_SOLD")
    ebit = bundle.get("OPERATING_PROFIT", "EBIT")
    ebitda = bundle.get("EBITDA")
    da = bundle.get("DEPRECIATION_AMORTIZATION")
    pat = bundle.get("NET_PROFIT", "PAT")
    eq = bundle.get("TOTAL_EQUITY", "SHAREHOLDERS_EQUITY")
    assets = bundle.get("TOTAL_ASSETS")
    cap_emp = bundle.get("CAPITAL_EMPLOYED")
    curr_liab = bundle.get("CURRENT_LIABILITIES")
    debt = bundle.get("TOTAL_DEBT")
    cash = bundle.get("CASH_AND_EQUIVALENTS")
    tax = bundle.get("TAX_EXPENSE")
    pbt = bundle.get("PROFIT_BEFORE_TAX")

    rev_v = rev.value if rev else None
    gp_v = gp.value if gp else (rev_v - cogs.value if (rev_v is not None and cogs is not None) else None)
    ebit_v = ebit.value if ebit else None
    ebitda_v = ebitda.value if ebitda else (ebit_v + da.value if (ebit_v is not None and da is not None) else None)
    pat_v = pat.value if pat else None

    results: list[CalculatedMetric] = []

    val, st, rsn = safe_divide(gp_v, rev_v, scale=Decimal("100"))
    results.append(make_metric(
        bundle=bundle, metric_id="GROSS_PROFIT_MARGIN", metric_name="Gross Profit Margin",
        category="PROFITABILITY", value=val, unit="PERCENT", status=st, status_reason=rsn,
        formula="(Gross Profit / Revenue) * 100", inputs=[gp, cogs, rev],
    ))

    val, st, rsn = safe_divide(ebit_v, rev_v, scale=Decimal("100"))
    results.append(make_metric(
        bundle=bundle, metric_id="OPERATING_PROFIT_MARGIN", metric_name="Operating Profit Margin",
        category="PROFITABILITY", value=val, unit="PERCENT", status=st, status_reason=rsn,
        formula="(Operating Profit / Revenue) * 100", inputs=[ebit, rev],
    ))

    val, st, rsn = safe_divide(ebitda_v, rev_v, scale=Decimal("100"))
    results.append(make_metric(
        bundle=bundle, metric_id="EBITDA_MARGIN", metric_name="EBITDA Margin",
        category="PROFITABILITY", value=val, unit="PERCENT", status=st, status_reason=rsn,
        formula="(EBITDA / Revenue) * 100", inputs=[ebitda, ebit, da, rev],
    ))

    val, st, rsn = safe_divide(pat_v, rev_v, scale=Decimal("100"))
    results.append(make_metric(
        bundle=bundle, metric_id="NET_PROFIT_MARGIN", metric_name="Net Profit Margin",
        category="PROFITABILITY", value=val, unit="PERCENT", status=st, status_reason=rsn,
        formula="(Net Profit / Revenue) * 100", inputs=[pat, rev],
    ))

    val, st, rsn = safe_divide(pat_v, eq.value if eq else None, scale=Decimal("100"))
    results.append(make_metric(
        bundle=bundle, metric_id="ROE", metric_name="Return on Equity",
        category="PROFITABILITY", value=val, unit="PERCENT", status=st, status_reason=rsn,
        formula="(Net Profit / Total Equity) * 100", inputs=[pat, eq],
    ))

    val, st, rsn = safe_divide(pat_v, assets.value if assets else None, scale=Decimal("100"))
    results.append(make_metric(
        bundle=bundle, metric_id="ROA", metric_name="Return on Assets",
        category="PROFITABILITY", value=val, unit="PERCENT", status=st, status_reason=rsn,
        formula="(Net Profit / Total Assets) * 100", inputs=[pat, assets],
    ))

    ce_v = cap_emp.value if cap_emp else (
        assets.value - curr_liab.value if (assets is not None and curr_liab is not None) else None
    )
    val, st, rsn = safe_divide(ebit_v, ce_v, scale=Decimal("100"))
    results.append(make_metric(
        bundle=bundle, metric_id="ROCE", metric_name="Return on Capital Employed",
        category="PROFITABILITY", value=val, unit="PERCENT", status=st, status_reason=rsn,
        formula="(EBIT / Capital Employed) * 100", inputs=[ebit, cap_emp, assets, curr_liab],
    ))

    # ROIC only when NOPAT and Invested Capital components exist
    inv_cap = (
        (debt.value + eq.value - cash.value)
        if (debt is not None and eq is not None and cash is not None)
        else None
    )
    nopat = None
    if ebit_v is not None and tax is not None and pbt is not None and pbt.value > 0:
        eff_tax = max(Decimal("0"), min(Decimal("1"), tax.value / pbt.value))
        nopat = ebit_v * (Decimal("1") - eff_tax)
    val, st, rsn = safe_divide(nopat, inv_cap, scale=Decimal("100"))
    if nopat is None or inv_cap is None:
        st = MetricStatus.UNAVAILABLE_MISSING_INPUTS
        val = None
        rsn = "ROIC requires EBIT, PBT, Tax, Total Debt, Equity, and Cash."
    results.append(make_metric(
        bundle=bundle, metric_id="ROIC", metric_name="Return on Invested Capital",
        category="PROFITABILITY", value=val, unit="PERCENT", status=st, status_reason=rsn,
        formula="(NOPAT / Invested Capital) * 100", inputs=[ebit, tax, pbt, debt, eq, cash],
    ))

    return results
