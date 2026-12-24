"""Deterministic Valuation Foundation calculators (M3.2)."""

from datetime import datetime, timezone
from decimal import Decimal

from app.fundamental.calculators.base import (
    CalculatedMetric,
    MetricStatus,
    PeriodFactBundle,
    make_metric,
    safe_divide,
)


def calculate_valuation(
    bundle: PeriodFactBundle,
    *,
    as_of: datetime | None = None,
    max_price_age_days: int = 7,
) -> list[CalculatedMetric]:
    pat = bundle.get("NET_PROFIT", "PAT")
    eq = bundle.get("TOTAL_EQUITY", "SHAREHOLDERS_EQUITY")
    rev = bundle.get("REVENUE", "REVENUE_FROM_OPERATIONS")
    ebitda = bundle.get("EBITDA")
    cfo = bundle.get("OPERATING_CASH_FLOW", "CFO")
    capex = bundle.get("CAPEX")
    debt = bundle.get("TOTAL_DEBT")
    cash = bundle.get("CASH_AND_EQUIVALENTS")
    shares_f = bundle.get("SHARES_OUTSTANDING")

    shares_v = bundle.shares_outstanding if bundle.shares_outstanding is not None else (
        shares_f.value if shares_f else None
    )
    price_v = bundle.market_price
    price_ts = bundle.market_price_timestamp
    ref_now = as_of or datetime.now(timezone.utc)
    price_stale = False
    if price_v is not None:
        if price_ts is None:
            price_stale = True
        else:
            ts_utc = price_ts if price_ts.tzinfo else price_ts.replace(tzinfo=timezone.utc)
            if (ref_now - ts_utc).days > max_price_age_days:
                price_stale = True

    eps_v, eps_st, eps_rsn = safe_divide(pat.value if pat else None, shares_v)
    bvps_v, bvps_st, bvps_rsn = safe_divide(eq.value if eq else None, shares_v)
    sps_v, _, _ = safe_divide(rev.value if rev else None, shares_v)

    results: list[CalculatedMetric] = [
        make_metric(
            bundle=bundle, metric_id="EPS", metric_name="Earnings Per Share",
            category="VALUATION", value=eps_v, unit=f"{bundle.currency}_PER_SHARE",
            status=eps_st, status_reason=eps_rsn,
            formula="Net Profit / Shares Outstanding", inputs=[pat, shares_f],
        ),
        make_metric(
            bundle=bundle, metric_id="BOOK_VALUE_PER_SHARE", metric_name="Book Value Per Share",
            category="VALUATION", value=bvps_v, unit=f"{bundle.currency}_PER_SHARE",
            status=bvps_st, status_reason=bvps_rsn,
            formula="Total Equity / Shares Outstanding", inputs=[eq, shares_f],
        ),
    ]

    def _price_ratio(
        metric_id: str,
        metric_name: str,
        denom_v: Decimal | None,
        formula: str,
        inputs: list,
    ) -> CalculatedMetric:
        if price_v is None:
            return make_metric(
                bundle=bundle, metric_id=metric_id, metric_name=metric_name,
                category="VALUATION", value=None, unit="MULTIPLE",
                status=MetricStatus.UNAVAILABLE_MISSING_INPUTS,
                status_reason="Missing timestamped market price.",
                formula=formula, inputs=inputs,
            )
        if price_stale:
            return make_metric(
                bundle=bundle, metric_id=metric_id, metric_name=metric_name,
                category="VALUATION", value=None, unit="MULTIPLE",
                status=MetricStatus.REQUIRES_VERIFICATION,
                status_reason=f"Market price is missing timestamp or older than {max_price_age_days} days.",
                formula=formula, inputs=inputs,
            )
        val, st, rsn = safe_divide(price_v, denom_v)
        return make_metric(
            bundle=bundle, metric_id=metric_id, metric_name=metric_name,
            category="VALUATION", value=val, unit="MULTIPLE",
            status=st, status_reason=rsn, formula=formula, inputs=inputs,
        )

    results.append(_price_ratio("PE_RATIO", "Price-to-Earnings (P/E)", eps_v, "Market Price / EPS", [pat, shares_f]))
    results.append(_price_ratio("PB_RATIO", "Price-to-Book (P/B)", bvps_v, "Market Price / BVPS", [eq, shares_f]))
    results.append(_price_ratio("PS_RATIO", "Price-to-Sales (P/S)", sps_v, "Market Price / Sales Per Share", [rev, shares_f]))

    # EV / EBITDA & FCF Yield
    mcap = (price_v * shares_v) if (price_v is not None and shares_v is not None and not price_stale) else None
    ev = (
        (mcap + debt.value - cash.value)
        if (mcap is not None and debt is not None and cash is not None)
        else None
    )
    if price_stale:
        ev_val, ev_st, ev_rsn = None, MetricStatus.REQUIRES_VERIFICATION, "Market price is stale."
    elif ev is None:
        ev_val, ev_st, ev_rsn = None, MetricStatus.UNAVAILABLE_MISSING_INPUTS, "Requires fresh Market Cap, Total Debt, and Cash."
    else:
        ev_val, ev_st, ev_rsn = safe_divide(ev, ebitda.value if ebitda else None)
    results.append(make_metric(
        bundle=bundle, metric_id="EV_TO_EBITDA", metric_name="EV / EBITDA",
        category="VALUATION", value=ev_val, unit="MULTIPLE", status=ev_st, status_reason=ev_rsn,
        formula="(Market Cap + Total Debt - Cash) / EBITDA", inputs=[debt, cash, ebitda, shares_f],
    ))

    fcf_v = (cfo.value - abs(capex.value)) if (cfo is not None and capex is not None) else None
    if price_stale:
        fy_val, fy_st, fy_rsn = None, MetricStatus.REQUIRES_VERIFICATION, "Market price is stale."
    else:
        fy_val, fy_st, fy_rsn = safe_divide(fcf_v, mcap, scale=Decimal("100"))
    results.append(make_metric(
        bundle=bundle, metric_id="FCF_YIELD", metric_name="Free Cash Flow Yield",
        category="VALUATION", value=fy_val, unit="PERCENT", status=fy_st, status_reason=fy_rsn,
        formula="(Free Cash Flow / Market Cap) * 100", inputs=[cfo, capex, shares_f],
    ))

    return results
