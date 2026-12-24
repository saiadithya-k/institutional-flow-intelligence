"""Deterministic Liquidity calculators (M3.2)."""

from app.fundamental.calculators.base import (
    CalculatedMetric,
    PeriodFactBundle,
    make_metric,
    safe_divide,
)


def calculate_liquidity(bundle: PeriodFactBundle) -> list[CalculatedMetric]:
    ca = bundle.get("CURRENT_ASSETS")
    cl = bundle.get("CURRENT_LIABILITIES")
    inv = bundle.get("INVENTORY")
    cash = bundle.get("CASH_AND_EQUIVALENTS")

    ca_v = ca.value if ca else None
    cl_v = cl.value if cl else None

    val, st, rsn = safe_divide(ca_v, cl_v)
    current = make_metric(
        bundle=bundle, metric_id="CURRENT_RATIO", metric_name="Current Ratio",
        category="LIQUIDITY", value=val, unit="RATIO", status=st, status_reason=rsn,
        formula="Current Assets / Current Liabilities", inputs=[ca, cl],
    )

    quick_num = (ca_v - inv.value) if (ca_v is not None and inv is not None) else None
    val, st, rsn = safe_divide(quick_num, cl_v)
    quick = make_metric(
        bundle=bundle, metric_id="QUICK_RATIO", metric_name="Quick Ratio",
        category="LIQUIDITY", value=val, unit="RATIO", status=st, status_reason=rsn,
        formula="(Current Assets - Inventory) / Current Liabilities", inputs=[ca, inv, cl],
    )

    val, st, rsn = safe_divide(cash.value if cash else None, cl_v)
    cash_r = make_metric(
        bundle=bundle, metric_id="CASH_RATIO", metric_name="Cash Ratio",
        category="LIQUIDITY", value=val, unit="RATIO", status=st, status_reason=rsn,
        formula="Cash & Equivalents / Current Liabilities", inputs=[cash, cl],
    )

    return [current, quick, cash_r]
