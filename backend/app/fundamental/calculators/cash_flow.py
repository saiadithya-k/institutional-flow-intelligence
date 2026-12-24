"""Deterministic Cash Flow calculators (M3.2)."""

from app.fundamental.calculators.base import (
    CalculatedMetric,
    MetricStatus,
    PeriodFactBundle,
    make_metric,
    safe_divide,
)


def calculate_cash_flow(bundle: PeriodFactBundle) -> list[CalculatedMetric]:
    cfo = bundle.get("OPERATING_CASH_FLOW", "CFO")
    cfi = bundle.get("INVESTING_CASH_FLOW", "CFI")
    cff = bundle.get("FINANCING_CASH_FLOW", "CFF")
    capex = bundle.get("CAPEX")
    pat = bundle.get("NET_PROFIT", "PAT")

    cfo_v = cfo.value if cfo else None
    cfi_v = cfi.value if cfi else None
    cff_v = cff.value if cff else None
    pat_v = pat.value if pat else None
    fcf_v = (cfo_v - abs(capex.value)) if (cfo_v is not None and capex is not None) else None

    results: list[CalculatedMetric] = [
        make_metric(
            bundle=bundle, metric_id="OPERATING_CASH_FLOW", metric_name="Operating Cash Flow",
            category="CASH_FLOW", value=cfo_v, unit=bundle.unit,
            status=MetricStatus.CALCULATED if cfo_v is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS,
            status_reason=None if cfo_v is not None else "Missing Operating Cash Flow.",
            formula="Reported Operating Cash Flow (CFO)", inputs=[cfo],
        ),
        make_metric(
            bundle=bundle, metric_id="INVESTING_CASH_FLOW", metric_name="Investing Cash Flow",
            category="CASH_FLOW", value=cfi_v, unit=bundle.unit,
            status=MetricStatus.CALCULATED if cfi_v is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS,
            status_reason=None if cfi_v is not None else "Missing Investing Cash Flow.",
            formula="Reported Investing Cash Flow (CFI)", inputs=[cfi],
        ),
        make_metric(
            bundle=bundle, metric_id="FINANCING_CASH_FLOW", metric_name="Financing Cash Flow",
            category="CASH_FLOW", value=cff_v, unit=bundle.unit,
            status=MetricStatus.CALCULATED if cff_v is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS,
            status_reason=None if cff_v is not None else "Missing Financing Cash Flow.",
            formula="Reported Financing Cash Flow (CFF)", inputs=[cff],
        ),
        make_metric(
            bundle=bundle, metric_id="FREE_CASH_FLOW", metric_name="Free Cash Flow",
            category="CASH_FLOW", value=fcf_v, unit=bundle.unit,
            status=MetricStatus.CALCULATED if fcf_v is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS,
            status_reason=None if fcf_v is not None else "Requires Operating Cash Flow and CapEx.",
            formula="Operating Cash Flow - |CapEx|", inputs=[cfo, capex],
        ),
    ]

    val, st, rsn = safe_divide(cfo_v, pat_v)
    results.append(make_metric(
        bundle=bundle, metric_id="CFO_TO_PAT", metric_name="CFO / PAT Ratio",
        category="CASH_FLOW", value=val, unit="RATIO", status=st, status_reason=rsn,
        formula="Operating Cash Flow / Net Profit", inputs=[cfo, pat],
    ))

    diff = (cfo_v - pat_v) if (cfo_v is not None and pat_v is not None) else None
    results.append(make_metric(
        bundle=bundle, metric_id="CFO_MINUS_PAT", metric_name="Cash Flow vs Reported Profit",
        category="CASH_FLOW", value=diff, unit=bundle.unit,
        status=MetricStatus.CALCULATED if diff is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS,
        status_reason=None if diff is not None else "Requires Operating Cash Flow and Net Profit.",
        formula="Operating Cash Flow - Net Profit", inputs=[cfo, pat],
    ))

    return results
