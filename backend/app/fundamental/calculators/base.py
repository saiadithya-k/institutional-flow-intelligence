"""Base contracts, validation, safe arithmetic, and TTM/period builders for M3.2."""

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from app.fundamental.enums import (
    AccountingScope,
    FactRevisionStatus,
    PeriodType,
    VerificationStatus,
)

CALCULATION_VERSION = "3.2.0"

FLOW_CONCEPTS: frozenset[str] = frozenset(
    {
        "REVENUE",
        "REVENUE_FROM_OPERATIONS",
        "GROSS_PROFIT",
        "COST_OF_GOODS_SOLD",
        "OPERATING_PROFIT",
        "EBIT",
        "EBITDA",
        "DEPRECIATION_AMORTIZATION",
        "INTEREST_EXPENSE",
        "NET_PROFIT",
        "PAT",
        "OPERATING_CASH_FLOW",
        "CFO",
        "INVESTING_CASH_FLOW",
        "CFI",
        "FINANCING_CASH_FLOW",
        "CFF",
        "CAPEX",
        "TAX_EXPENSE",
        "PROFIT_BEFORE_TAX",
        "DIVIDENDS_PAID",
    }
)

STOCK_CONCEPTS: frozenset[str] = frozenset(
    {
        "TOTAL_ASSETS",
        "CURRENT_ASSETS",
        "CASH_AND_EQUIVALENTS",
        "TRADE_RECEIVABLES",
        "INVENTORY",
        "CURRENT_LIABILITIES",
        "TRADE_PAYABLES",
        "TOTAL_EQUITY",
        "SHAREHOLDERS_EQUITY",
        "TOTAL_DEBT",
        "LONG_TERM_DEBT",
        "SHORT_TERM_DEBT",
        "CAPITAL_EMPLOYED",
        "SHARES_OUTSTANDING",
    }
)


class MetricStatus(str, Enum):
    CALCULATED = "CALCULATED"
    UNAVAILABLE_MISSING_INPUTS = "UNAVAILABLE_MISSING_INPUTS"
    INVALID_INCONSISTENT_INPUTS = "INVALID_INCONSISTENT_INPUTS"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    REQUIRES_VERIFICATION = "REQUIRES_VERIFICATION"


class AnomalySeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class FactInput(BaseModel):
    """Normalized financial fact input preserving full provenance."""

    fact_id: int
    source_filing_id: int
    instrument_id: int
    concept: str
    value: Decimal
    unit: str = "INR_CRORES"
    currency: str = "INR"
    period_type: PeriodType
    financial_year: str
    fiscal_quarter: str = "FY"
    period_start: date
    period_end: date
    accounting_scope: AccountingScope
    revision_status: FactRevisionStatus = FactRevisionStatus.ORIGINAL
    revision_number: int = 1
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED


class CalculatedMetric(BaseModel):
    """Reproducible financial metric with complete source-fact provenance."""

    instrument_id: int
    metric_id: str
    metric_name: str
    category: str
    value: Decimal | None = None
    unit: str
    currency: str
    status: MetricStatus
    status_reason: str | None = None
    period_label: str
    period_type: PeriodType
    accounting_scope: AccountingScope
    period_start: date
    period_end: date
    input_fact_ids: list[int] = Field(default_factory=list)
    source_filing_ids: list[int] = Field(default_factory=list)
    formula: str
    calculation_version: str = CALCULATION_VERSION
    calculated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    verification_status: VerificationStatus = VerificationStatus.VERIFIED


class FinancialAnomalyFlag(BaseModel):
    """Deterministic investigation flag (not an automatic fraud accusation)."""

    rule_id: str
    title: str
    severity: AnomalySeverity
    category: str
    period_label: str
    accounting_scope: AccountingScope
    triggering_inputs: dict[str, Any] = Field(default_factory=dict)
    explanation: str


class DataQualityReport(BaseModel):
    """Financial input validation and completeness diagnostics."""

    instrument_id: int
    total_facts: int = 0
    valid_facts: int = 0
    restated_facts: int = 0
    duplicate_facts: int = 0
    unit_mismatches: int = 0
    currency_mismatches: int = 0
    inconsistent_periods: int = 0
    missing_concepts: list[str] = Field(default_factory=list)
    completeness_pct: float = 0.0
    issues: list[str] = Field(default_factory=list)


@dataclass
class PeriodFactBundle:
    """Validated facts for a single (period_type, financial_year, fiscal_quarter, accounting_scope)."""

    instrument_id: int
    period_type: PeriodType
    financial_year: str
    fiscal_quarter: str
    period_start: date
    period_end: date
    accounting_scope: AccountingScope
    currency: str
    unit: str
    facts: dict[str, FactInput] = field(default_factory=dict)
    has_unit_mismatch: bool = False
    has_currency_mismatch: bool = False
    has_unverified_inputs: bool = False
    market_price: Decimal | None = None
    market_price_timestamp: datetime | None = None
    shares_outstanding: Decimal | None = None

    @property
    def period_label(self) -> str:
        if self.period_type == PeriodType.QUARTERLY:
            return f"{self.financial_year}-{self.fiscal_quarter}"
        if self.period_type == PeriodType.TTM:
            return f"TTM-{self.period_end.isoformat()}"
        return self.financial_year

    def get(self, *aliases: str) -> FactInput | None:
        for alias in aliases:
            if alias in self.facts:
                return self.facts[alias]
        return None


def make_metric(
    *,
    bundle: PeriodFactBundle,
    metric_id: str,
    metric_name: str,
    category: str,
    value: Decimal | None,
    unit: str,
    status: MetricStatus,
    formula: str,
    inputs: list[FactInput | None],
    status_reason: str | None = None,
) -> CalculatedMetric:
    valid_inputs = [i for i in inputs if i is not None]
    fact_ids = sorted({i.fact_id for i in valid_inputs if i.fact_id > 0})
    filing_ids = sorted({i.source_filing_id for i in valid_inputs if i.source_filing_id > 0})
    ver_status = VerificationStatus.VERIFIED
    if any(i.verification_status == VerificationStatus.UNVERIFIED for i in valid_inputs):
        ver_status = VerificationStatus.UNVERIFIED
    if any(i.verification_status == VerificationStatus.RESTATED for i in valid_inputs):
        ver_status = VerificationStatus.RESTATED
    if bundle.has_unit_mismatch or bundle.has_currency_mismatch:
        status = MetricStatus.INVALID_INCONSISTENT_INPUTS
        value = None
        status_reason = status_reason or "Unit or currency mismatch across period inputs."

    return CalculatedMetric(
        instrument_id=bundle.instrument_id,
        metric_id=metric_id,
        metric_name=metric_name,
        category=category,
        value=value.quantize(Decimal("0.0001")) if value is not None else None,
        unit=unit,
        currency=bundle.currency,
        status=status,
        status_reason=status_reason,
        period_label=bundle.period_label,
        period_type=bundle.period_type,
        accounting_scope=bundle.accounting_scope,
        period_start=bundle.period_start,
        period_end=bundle.period_end,
        input_fact_ids=fact_ids,
        source_filing_ids=filing_ids,
        formula=formula,
        verification_status=ver_status,
    )


def safe_divide(
    numerator: Decimal | None,
    denominator: Decimal | None,
    *,
    scale: Decimal = Decimal("1"),
    allow_negative_den: bool = False,
    allow_zero_den: bool = False,
) -> tuple[Decimal | None, MetricStatus, str | None]:
    if numerator is None or denominator is None:
        return None, MetricStatus.UNAVAILABLE_MISSING_INPUTS, "Missing required numerator or denominator."
    if denominator == 0 and not allow_zero_den:
        return None, MetricStatus.INVALID_INCONSISTENT_INPUTS, "Zero denominator."
    if denominator < 0 and not allow_negative_den:
        return None, MetricStatus.NOT_APPLICABLE, "Negative denominator makes ratio not meaningful."
    try:
        res = (numerator / denominator) * scale
        return res, MetricStatus.CALCULATED, None
    except (InvalidOperation, ZeroDivisionError) as exc:
        return None, MetricStatus.INVALID_INCONSISTENT_INPUTS, str(exc)


def validate_and_build_period_bundles(
    facts: list[FactInput],
    *,
    instrument_id: int,
    expected_currency: str = "INR",
    required_concepts: tuple[str, ...] = (
        "REVENUE",
        "OPERATING_PROFIT",
        "NET_PROFIT",
        "TOTAL_ASSETS",
        "TOTAL_EQUITY",
        "OPERATING_CASH_FLOW",
    ),
) -> tuple[list[PeriodFactBundle], DataQualityReport]:
    """Group facts by (period_type, financial_year, fiscal_quarter, accounting_scope) with validation."""
    report = DataQualityReport(instrument_id=instrument_id, total_facts=len(facts))
    grouped: dict[tuple[PeriodType, str, str, AccountingScope], PeriodFactBundle] = {}
    seen_exact: set[tuple[str, str, str, str, int]] = set()

    for f in facts:
        if f.revision_status == FactRevisionStatus.SUPERSEDED:
            continue
        if f.revision_status == FactRevisionStatus.RESTATED:
            report.restated_facts += 1
        if f.period_start > f.period_end:
            report.inconsistent_periods += 1
            report.issues.append(f"Inconsistent period dates for fact_id={f.fact_id} ({f.concept}).")
            continue

        dedup_key = (
            f.period_type.value,
            f.financial_year,
            f.fiscal_quarter,
            f.accounting_scope.value,
            f.fact_id,
        )
        if dedup_key in seen_exact:
            report.duplicate_facts += 1
            continue
        seen_exact.add(dedup_key)

        key = (f.period_type, f.financial_year, f.fiscal_quarter, f.accounting_scope)
        bundle = grouped.get(key)
        if bundle is None:
            bundle = PeriodFactBundle(
                instrument_id=instrument_id,
                period_type=f.period_type,
                financial_year=f.financial_year,
                fiscal_quarter=f.fiscal_quarter,
                period_start=f.period_start,
                period_end=f.period_end,
                accounting_scope=f.accounting_scope,
                currency=f.currency,
                unit=f.unit,
            )
            grouped[key] = bundle

        if f.currency != expected_currency or f.currency != bundle.currency:
            bundle.has_currency_mismatch = True
            report.currency_mismatches += 1
            report.issues.append(f"Currency mismatch on {f.concept}: {f.currency} vs {bundle.currency}.")
        if f.unit != bundle.unit and f.concept != "SHARES_OUTSTANDING" and f.unit != "SHARES":
            bundle.has_unit_mismatch = True
            report.unit_mismatches += 1
            report.issues.append(f"Unit mismatch on {f.concept}: {f.unit} vs {bundle.unit}.")
        if f.verification_status == VerificationStatus.UNVERIFIED:
            bundle.has_unverified_inputs = True

        existing = bundle.facts.get(f.concept)
        if existing is None or f.revision_number > existing.revision_number:
            bundle.facts[f.concept] = f
            report.valid_facts += 1
        elif f.revision_number == existing.revision_number:
            report.duplicate_facts += 1

    bundles = sorted(grouped.values(), key=lambda b: (b.period_end, b.accounting_scope.value))
    if bundles:
        latest = bundles[-1]
        for req in required_concepts:
            aliases = (req, "REVENUE_FROM_OPERATIONS") if req == "REVENUE" else (
                ("PAT", "NET_PROFIT") if req == "NET_PROFIT" else (
                    ("CFO", "OPERATING_CASH_FLOW") if req == "OPERATING_CASH_FLOW" else (req,)
                )
            )
            if latest.get(*aliases) is None:
                report.missing_concepts.append(req)
        present = len(required_concepts) - len(report.missing_concepts)
        report.completeness_pct = round((present / len(required_concepts)) * 100.0, 2)
    return bundles, report


def build_ttm_bundle(quarterly_bundles: list[PeriodFactBundle]) -> PeriodFactBundle | None:
    """Construct a TTM bundle only when 4 compatible, distinct, contiguous quarters exist.

    Sums flow concepts and takes the latest quarter's balance-sheet stock concepts
    (never adding balance-sheet snapshots across quarters).
    """
    if len(quarterly_bundles) < 4:
        return None
    ordered = sorted(quarterly_bundles, key=lambda b: b.period_end)[-4:]
    scopes = {b.accounting_scope for b in ordered}
    currencies = {b.currency for b in ordered}
    if len(scopes) != 1 or len(currencies) != 1:
        return None
    if len({b.period_end for b in ordered}) != 4:
        return None
    # Verify approximate contiguity (each consecutive quarter gap <= 10 days)
    for i in range(1, 4):
        gap = (ordered[i].period_start - ordered[i - 1].period_end).days
        if gap < -2 or gap > 10:
            return None

    latest = ordered[-1]
    ttm = PeriodFactBundle(
        instrument_id=latest.instrument_id,
        period_type=PeriodType.TTM,
        financial_year=latest.financial_year,
        fiscal_quarter="TTM",
        period_start=ordered[0].period_start,
        period_end=latest.period_end,
        accounting_scope=latest.accounting_scope,
        currency=latest.currency,
        unit=latest.unit,
        has_unit_mismatch=any(b.has_unit_mismatch for b in ordered),
        has_currency_mismatch=any(b.has_currency_mismatch for b in ordered),
        has_unverified_inputs=any(b.has_unverified_inputs for b in ordered),
        market_price=latest.market_price,
        market_price_timestamp=latest.market_price_timestamp,
        shares_outstanding=latest.shares_outstanding,
    )

    all_concepts = set().union(*(b.facts.keys() for b in ordered))
    for concept in all_concepts:
        if concept in STOCK_CONCEPTS:
            if concept in latest.facts:
                ttm.facts[concept] = latest.facts[concept]
        elif concept in FLOW_CONCEPTS or all(concept in b.facts for b in ordered):
            if all(concept in b.facts for b in ordered):
                total_val = sum((b.facts[concept].value for b in ordered), Decimal("0"))
                base_fact = latest.facts[concept]
                ttm.facts[concept] = base_fact.model_copy(
                    update={
                        "value": total_val,
                        "period_type": PeriodType.TTM,
                        "period_start": ordered[0].period_start,
                        "period_end": latest.period_end,
                    }
                )
    return ttm
