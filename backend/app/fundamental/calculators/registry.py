"""FundamentalCalculationEngine orchestrating all M3.2 deterministic tracks."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.fundamental.calculators.anomaly_detection import detect_financial_anomalies
from app.fundamental.calculators.base import (
    CALCULATION_VERSION,
    CalculatedMetric,
    DataQualityReport,
    FactInput,
    FinancialAnomalyFlag,
    PeriodFactBundle,
    build_ttm_bundle,
    validate_and_build_period_bundles,
)
from app.fundamental.calculators.cash_flow import calculate_cash_flow
from app.fundamental.calculators.efficiency import calculate_efficiency
from app.fundamental.calculators.earnings_quality import calculate_earnings_quality
from app.fundamental.calculators.growth import calculate_growth
from app.fundamental.calculators.leverage import calculate_leverage
from app.fundamental.calculators.liquidity import calculate_liquidity
from app.fundamental.calculators.profitability import calculate_profitability
from app.fundamental.calculators.valuation import calculate_valuation
from app.fundamental.enums import AccountingScope, PeriodType


class FundamentalAnalysisResult(BaseModel):
    """Complete deterministic M3.2 output for an instrument."""

    instrument_id: int
    calculation_version: str = CALCULATION_VERSION
    accounting_scope: AccountingScope
    annual_metrics: list[CalculatedMetric] = Field(default_factory=list)
    quarterly_metrics: list[CalculatedMetric] = Field(default_factory=list)
    ttm_metrics: list[CalculatedMetric] = Field(default_factory=list)
    trends: list[CalculatedMetric] = Field(default_factory=list)
    anomalies: list[FinancialAnomalyFlag] = Field(default_factory=list)
    data_quality: DataQualityReport


class FundamentalCalculationEngine:
    """Runs separate annual, quarterly, and TTM calculation tracks without mixing periods."""

    def _compute_bundle_metrics(
        self,
        bundle: PeriodFactBundle,
        *,
        yoy_prior: PeriodFactBundle | None = None,
        seq_prior: PeriodFactBundle | None = None,
        series: list[PeriodFactBundle] | None = None,
        as_of: datetime | None = None,
    ) -> list[CalculatedMetric]:
        metrics: list[CalculatedMetric] = []
        metrics.extend(calculate_profitability(bundle))
        metrics.extend(
            calculate_growth(
                bundle,
                yoy_prior=yoy_prior,
                seq_prior=seq_prior,
                annual_series=series if bundle.period_type == PeriodType.ANNUAL else None,
            )
        )
        metrics.extend(calculate_liquidity(bundle))
        metrics.extend(calculate_leverage(bundle))
        metrics.extend(calculate_efficiency(bundle))
        metrics.extend(calculate_cash_flow(bundle))
        metrics.extend(
            calculate_earnings_quality(bundle, prior=yoy_prior, historical_series=series)
        )
        metrics.extend(calculate_valuation(bundle, as_of=as_of))
        return metrics

    def evaluate(
        self,
        *,
        instrument_id: int,
        facts: list[FactInput],
        accounting_scope: AccountingScope = AccountingScope.CONSOLIDATED,
        expected_currency: str = "INR",
        market_price: Decimal | None = None,
        market_price_timestamp: datetime | None = None,
        shares_outstanding: Decimal | None = None,
        as_of: datetime | None = None,
    ) -> FundamentalAnalysisResult:
        scoped_facts = [f for f in facts if f.accounting_scope == accounting_scope]
        bundles, quality_report = validate_and_build_period_bundles(
            scoped_facts,
            instrument_id=instrument_id,
            expected_currency=expected_currency,
        )
        for b in bundles:
            b.market_price = market_price
            b.market_price_timestamp = market_price_timestamp
            b.shares_outstanding = shares_outstanding

        annual_bundles = [b for b in bundles if b.period_type == PeriodType.ANNUAL]
        quarterly_bundles = [b for b in bundles if b.period_type == PeriodType.QUARTERLY]

        annual_metrics_by_period: list[list[CalculatedMetric]] = []
        for idx, b in enumerate(annual_bundles):
            prior = annual_bundles[idx - 1] if idx > 0 else None
            annual_metrics_by_period.append(
                self._compute_bundle_metrics(
                    b, yoy_prior=prior, series=annual_bundles[: idx + 1], as_of=as_of
                )
            )

        quarterly_metrics_by_period: list[list[CalculatedMetric]] = []
        for idx, b in enumerate(quarterly_bundles):
            seq_prior = quarterly_bundles[idx - 1] if idx > 0 else None
            yoy_prior = next(
                (
                    cand
                    for cand in quarterly_bundles[:idx]
                    if cand.fiscal_quarter == b.fiscal_quarter and cand.financial_year != b.financial_year
                ),
                None,
            )
            quarterly_metrics_by_period.append(
                self._compute_bundle_metrics(
                    b,
                    yoy_prior=yoy_prior,
                    seq_prior=seq_prior,
                    series=quarterly_bundles[: idx + 1],
                    as_of=as_of,
                )
            )

        ttm_bundle = build_ttm_bundle(quarterly_bundles)
        ttm_metrics = (
            self._compute_bundle_metrics(ttm_bundle, as_of=as_of)
            if ttm_bundle is not None
            else []
        )

        latest_annual = annual_metrics_by_period[-1] if annual_metrics_by_period else []
        latest_quarterly = quarterly_metrics_by_period[-1] if quarterly_metrics_by_period else []

        anomalies: list[FinancialAnomalyFlag] = []
        if annual_bundles:
            anomalies.extend(
                detect_financial_anomalies(
                    curr=annual_bundles[-1],
                    prior=annual_bundles[-2] if len(annual_bundles) >= 2 else None,
                    curr_metrics=latest_annual,
                    prior_metrics=annual_metrics_by_period[-2] if len(annual_metrics_by_period) >= 2 else None,
                )
            )
        if quarterly_bundles:
            q_prior = next(
                (
                    cand
                    for cand in quarterly_bundles[:-1]
                    if cand.fiscal_quarter == quarterly_bundles[-1].fiscal_quarter
                ),
                quarterly_bundles[-2] if len(quarterly_bundles) >= 2 else None,
            )
            anomalies.extend(
                detect_financial_anomalies(
                    curr=quarterly_bundles[-1],
                    prior=q_prior,
                    curr_metrics=latest_quarterly,
                    prior_metrics=quarterly_metrics_by_period[-2] if len(quarterly_metrics_by_period) >= 2 else None,
                    annual_metrics=latest_annual,
                )
            )

        trends = [m for grp in annual_metrics_by_period for m in grp] + [
            m for grp in quarterly_metrics_by_period for m in grp
        ]

        return FundamentalAnalysisResult(
            instrument_id=instrument_id,
            accounting_scope=accounting_scope,
            annual_metrics=latest_annual,
            quarterly_metrics=latest_quarterly,
            ttm_metrics=ttm_metrics,
            trends=trends,
            anomalies=anomalies,
            data_quality=quality_report,
        )
