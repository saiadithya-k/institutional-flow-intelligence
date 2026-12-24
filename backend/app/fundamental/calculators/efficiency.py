"""Deterministic Efficiency & Working Capital Cycle calculators (M3.2)."""

from decimal import Decimal

from app.fundamental.calculators.base import (
    CalculatedMetric,
    MetricStatus,
    PeriodFactBundle,
    make_metric,
    safe_divide,
)


def calculate_efficiency(bundle: PeriodFactBundle) -> list[CalculatedMetric]:
    rev = bundle.get("REVENUE", "REVENUE_FROM_OPERATIONS")
    cogs = bundle.get("COST_OF_GOODS_SOLD")
    assets = bundle.get("TOTAL_ASSETS")
    inv = bundle.get("INVENTORY")
    rec = bundle.get("TRADE_RECEIVABLES")
    pay = bundle.get("TRADE_PAYABLES")

    days_in_period = Decimal(str(max(1, (bundle.period_end - bundle.period_start).days + 1)))
    rev_v = rev.value if rev else None
    cogs_v = cogs.value if cogs else rev_v

    val, st, rsn = safe_divide(rev_v, assets.value if assets else None)
    asset_turnover = make_metric(
        bundle=bundle, metric_id="ASSET_TURNOVER", metric_name="Asset Turnover",
        category="EFFICIENCY", value=val, unit="RATIO", status=st, status_reason=rsn,
        formula="Revenue / Total Assets", inputs=[rev, assets],
    )

    inv_days_v, inv_st, inv_rsn = safe_divide(inv.value if inv else None, cogs_v, scale=days_in_period)
    inv_days = make_metric(
        bundle=bundle, metric_id="INVENTORY_DAYS", metric_name="Inventory Days (DIO)",
        category="EFFICIENCY", value=inv_days_v, unit="DAYS", status=inv_st, status_reason=inv_rsn,
        formula="(Inventory / COGS) * Period Days", inputs=[inv, cogs, rev],
    )

    deb_days_v, deb_st, deb_rsn = safe_divide(rec.value if rec else None, rev_v, scale=days_in_period)
    deb_days = make_metric(
        bundle=bundle, metric_id="DEBTOR_DAYS", metric_name="Debtor Days (DSO)",
        category="EFFICIENCY", value=deb_days_v, unit="DAYS", status=deb_st, status_reason=deb_rsn,
        formula="(Trade Receivables / Revenue) * Period Days", inputs=[rec, rev],
    )

    cred_days_v, cred_st, cred_rsn = safe_divide(pay.value if pay else None, cogs_v, scale=days_in_period)
    cred_days = make_metric(
        bundle=bundle, metric_id="CREDITOR_DAYS", metric_name="Creditor Days (DPO)",
        category="EFFICIENCY", value=cred_days_v, unit="DAYS", status=cred_st, status_reason=cred_rsn,
        formula="(Trade Payables / COGS) * Period Days", inputs=[pay, cogs, rev],
    )

    ccc_v = (
        (inv_days_v + deb_days_v - cred_days_v)
        if (inv_days_v is not None and deb_days_v is not None and cred_days_v is not None)
        else None
    )
    ccc_st = MetricStatus.CALCULATED if ccc_v is not None else MetricStatus.UNAVAILABLE_MISSING_INPUTS
    ccc_rsn = None if ccc_v is not None else "Requires Inventory Days, Debtor Days, and Creditor Days."

    wc_cycle = make_metric(
        bundle=bundle, metric_id="WORKING_CAPITAL_CYCLE", metric_name="Working Capital Cycle",
        category="EFFICIENCY", value=ccc_v, unit="DAYS", status=ccc_st, status_reason=ccc_rsn,
        formula="Inventory Days + Debtor Days - Creditor Days", inputs=[inv, rec, pay, cogs, rev],
    )
    ccc = make_metric(
        bundle=bundle, metric_id="CASH_CONVERSION_CYCLE", metric_name="Cash Conversion Cycle",
        category="EFFICIENCY", value=ccc_v, unit="DAYS", status=ccc_st, status_reason=ccc_rsn,
        formula="DIO + DSO - DPO", inputs=[inv, rec, pay, cogs, rev],
    )

    return [asset_turnover, inv_days, deb_days, cred_days, wc_cycle, ccc]
