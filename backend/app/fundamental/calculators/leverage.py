"""Deterministic Leverage and Debt calculators (M3.2)."""

from app.fundamental.calculators.base import (
    CalculatedMetric,
    MetricStatus,
    PeriodFactBundle,
    make_metric,
    safe_divide,
)


def calculate_leverage(bundle: PeriodFactBundle) -> list[CalculatedMetric]:
    debt = bundle.get("TOTAL_DEBT")
    lt_debt = bundle.get("LONG_TERM_DEBT")
    st_debt = bundle.get("SHORT_TERM_DEBT")
    cash = bundle.get("CASH_AND_EQUIVALENTS")
    eq = bundle.get("TOTAL_EQUITY", "SHAREHOLDERS_EQUITY")
    ebit = bundle.get("OPERATING_PROFIT", "EBIT")
    da = bundle.get("DEPRECIATION_AMORTIZATION")
    interest = bundle.get("INTEREST_EXPENSE")
    ebitda = bundle.get("EBITDA")
    ebitda_v = ebitda.value if ebitda else (
        (ebit.value + da.value) if (ebit is not None and da is not None) else None
    )

    debt_v = debt.value if debt else (
        (lt_debt.value + st_debt.value) if (lt_debt is not None and st_debt is not None) else None
    )
    net_debt_v = (debt_v - cash.value) if (debt_v is not None and cash is not None) else None

    results: list[CalculatedMetric] = [
        make_metric(
            bundle=bundle, metric_id="TOTAL_DEBT", metric_name="Total Debt",
            category="LEVERAGE", value=debt_v, unit=bundle.unit,
            status=MetricStatus.CALCULATED if debt_v is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS,
            status_reason=None if debt_v is not None else "Missing Total Debt or LT+ST Debt.",
            formula="Total Debt (or Long-Term Debt + Short-Term Debt)",
            inputs=[debt, lt_debt, st_debt],
        ),
        make_metric(
            bundle=bundle, metric_id="NET_DEBT", metric_name="Net Debt",
            category="LEVERAGE", value=net_debt_v, unit=bundle.unit,
            status=MetricStatus.CALCULATED if net_debt_v is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS,
            status_reason=None if net_debt_v is not None else "Missing Total Debt or Cash & Equivalents.",
            formula="Total Debt - Cash & Equivalents",
            inputs=[debt, lt_debt, st_debt, cash],
        ),
    ]

    val, st, rsn = safe_divide(debt_v, eq.value if eq else None)
    results.append(make_metric(
        bundle=bundle, metric_id="DEBT_TO_EQUITY", metric_name="Debt-to-Equity",
        category="LEVERAGE", value=val, unit="RATIO", status=st, status_reason=rsn,
        formula="Total Debt / Total Equity", inputs=[debt, lt_debt, st_debt, eq],
    ))

    val, st, rsn = safe_divide(ebit.value if ebit else None, interest.value if interest else None)
    results.append(make_metric(
        bundle=bundle, metric_id="INTEREST_COVERAGE", metric_name="Interest Coverage",
        category="LEVERAGE", value=val, unit="RATIO", status=st, status_reason=rsn,
        formula="EBIT / Interest Expense", inputs=[ebit, interest],
    ))

    val, st, rsn = safe_divide(debt_v, ebitda_v)
    results.append(make_metric(
        bundle=bundle, metric_id="DEBT_TO_EBITDA", metric_name="Debt-to-EBITDA",
        category="LEVERAGE", value=val, unit="RATIO", status=st, status_reason=rsn,
        formula="Total Debt / EBITDA", inputs=[debt, lt_debt, st_debt, ebitda, ebit, da],
    ))

    return results
