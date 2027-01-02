"""Turns SEC XBRL facts into the inputs of the existing M3.2 calculators."""

from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from app.fundamental.calculators.base import STOCK_CONCEPTS, FactInput
from app.fundamental.enums import AccountingScope, FactRevisionStatus, PeriodType, VerificationStatus
from app.sec_edgar.models import SecXbrlFact

# IFI concept -> US-GAAP tags, best first.
CONCEPT_TAGS: dict[str, tuple[str, ...]] = {
    "REVENUE": (
        "RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
    ),
    "COST_OF_GOODS_SOLD": ("CostOfGoodsAndServicesSold", "CostOfRevenue"),
    "GROSS_PROFIT": ("GrossProfit",),
    "OPERATING_PROFIT": ("OperatingIncomeLoss",),
    "DEPRECIATION_AMORTIZATION": (
        "DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
    ),
    "INTEREST_EXPENSE": ("InterestExpense", "InterestExpenseNonoperating"),
    "PROFIT_BEFORE_TAX": (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ),
    "TAX_EXPENSE": ("IncomeTaxExpenseBenefit",),
    "NET_PROFIT": ("NetIncomeLoss", "ProfitLoss"),
    "OPERATING_CASH_FLOW": (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ),
    "INVESTING_CASH_FLOW": ("NetCashProvidedByUsedInInvestingActivities",),
    "FINANCING_CASH_FLOW": ("NetCashProvidedByUsedInFinancingActivities",),
    "CAPEX": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
    "TOTAL_ASSETS": ("Assets",),
    "CURRENT_ASSETS": ("AssetsCurrent",),
    "CASH_AND_EQUIVALENTS": (
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ),
    "TRADE_RECEIVABLES": ("AccountsReceivableNetCurrent", "ReceivablesNetCurrent"),
    "INVENTORY": ("InventoryNet",),
    "CURRENT_LIABILITIES": ("LiabilitiesCurrent",),
    "TRADE_PAYABLES": ("AccountsPayableCurrent",),
    "TOTAL_EQUITY": (
        "StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
    "LONG_TERM_DEBT": ("LongTermDebtNoncurrent",),
    "SHORT_TERM_DEBT": ("LongTermDebtCurrent", "DebtCurrent"),
    "TOTAL_DEBT": ("DebtLongtermAndShorttermCombinedAmount", "LongTermDebt"),
    "SHARES_OUTSTANDING": (
        "CommonStockSharesOutstanding", "WeightedAverageNumberOfDilutedSharesOutstanding",
    ),
}
ALL_TAGS = frozenset(tag for tags in CONCEPT_TAGS.values() for tag in tags)


def _period_type(start: date, end: date) -> PeriodType | None:
    days = (end - start).days
    if 350 <= days <= 380:
        return PeriodType.ANNUAL
    if 80 <= days <= 100:
        return PeriodType.QUARTERLY
    return None  # Half-year and nine-month totals would mix periods.


def build_fact_inputs(rows: Iterable[SecXbrlFact], *, instrument_id: int, as_of: date | None = None) -> list[FactInput]:
    """Pick one value per concept and period. With `as_of`, only facts already filed by then are used."""
    usable = [
        r
        for r in rows
        if r.taxonomy == "us-gaap" and r.end_date is not None and (as_of is None or r.filed_date <= as_of)
    ]
    # The newest filing holds the current value of a period, including any correction.
    newest: dict[tuple[str, date | None, date], SecXbrlFact] = {}
    first_value: dict[tuple[str, date | None, date], tuple[date, Decimal]] = {}
    for r in usable:
        if r.unit not in ("USD", "shares"):
            continue
        key = (r.concept, r.start_date, r.end_date)
        if key not in newest or r.filed_date > newest[key].filed_date:
            newest[key] = r
        if key not in first_value or r.filed_date < first_value[key][0]:
            first_value[key] = (r.filed_date, r.value)

    periods: dict[tuple[PeriodType, date], date] = {}
    for (concept, start, end), _ in newest.items():
        if start is None or concept not in (*CONCEPT_TAGS["REVENUE"], *CONCEPT_TAGS["NET_PROFIT"]):
            continue
        kind = _period_type(start, end)
        if kind is not None:
            periods[(kind, end)] = start

    by_tag_end: dict[tuple[str, date], list[SecXbrlFact]] = {}
    for (tag, _, end), r in newest.items():
        by_tag_end.setdefault((tag, end), []).append(r)

    out: list[FactInput] = []
    for (kind, end), start in periods.items():
        found: dict[str, SecXbrlFact] = {}
        for concept, tags in CONCEPT_TAGS.items():
            for tag in tags:
                options = by_tag_end.get((tag, end), [])
                instants = [r for r in options if r.start_date is None] if concept in STOCK_CONCEPTS else []
                spans = [r for r in options if r.start_date and _period_type(r.start_date, end) == kind]
                row = next(iter(instants or spans), None)
                if row is not None:
                    found[concept] = row
                    break
        for concept, row in found.items():
            changed = first_value[(row.concept, row.start_date, row.end_date)][1] != row.value
            out.append(_fact(concept, row.value, row, instrument_id, kind, start, end, restated=changed))
        if "TOTAL_DEBT" not in found and "LONG_TERM_DEBT" in found:
            total = found["LONG_TERM_DEBT"].value + (
                found["SHORT_TERM_DEBT"].value if "SHORT_TERM_DEBT" in found else Decimal("0")
            )
            derived = _fact("TOTAL_DEBT", total, found["LONG_TERM_DEBT"], instrument_id, kind, start, end)
            # Not a stored fact. With the same id as the long-term debt it would be dropped as a duplicate.
            out.append(derived.model_copy(update={"fact_id": -derived.fact_id}))
    return out


def _fact(
    concept: str, value: Decimal, row: SecXbrlFact, instrument_id: int, kind: PeriodType,
    start: date, end: date, *, restated: bool = False,
) -> FactInput:
    quarter = f"Q{(end.month - 1) // 3 + 1}" if kind == PeriodType.QUARTERLY else "FY"
    # The label uses the period's end date: a fiscal year can end in any month.
    label = f"{end.year}-{end.month:02d}"
    shares = concept == "SHARES_OUTSTANDING"
    return FactInput(
        fact_id=row.id or 0,
        source_filing_id=0,
        instrument_id=instrument_id,
        concept=concept,
        value=value,
        unit="SHARES" if shares else "USD",
        currency="USD",
        period_type=kind,
        financial_year=label,
        fiscal_quarter=quarter,
        period_start=start,
        period_end=end,
        accounting_scope=AccountingScope.CONSOLIDATED,
        revision_status=FactRevisionStatus.RESTATED if restated else FactRevisionStatus.ORIGINAL,
        verification_status=VerificationStatus.VERIFIED,
    )
