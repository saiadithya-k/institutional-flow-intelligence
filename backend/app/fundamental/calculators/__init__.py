"""M3.2 Deterministic Financial Intelligence Engine calculators package."""

from app.fundamental.calculators.anomaly_detection import detect_financial_anomalies
from app.fundamental.calculators.base import (
    CALCULATION_VERSION,
    AnomalySeverity,
    CalculatedMetric,
    DataQualityReport,
    FactInput,
    FinancialAnomalyFlag,
    MetricStatus,
    PeriodFactBundle,
    build_ttm_bundle,
    safe_divide,
    validate_and_build_period_bundles,
)
from app.fundamental.calculators.cash_flow import calculate_cash_flow
from app.fundamental.calculators.earnings_quality import calculate_earnings_quality
from app.fundamental.calculators.efficiency import calculate_efficiency
from app.fundamental.calculators.growth import calculate_growth
from app.fundamental.calculators.leverage import calculate_leverage
from app.fundamental.calculators.liquidity import calculate_liquidity
from app.fundamental.calculators.profitability import calculate_profitability
from app.fundamental.calculators.registry import (
    FundamentalAnalysisResult,
    FundamentalCalculationEngine,
)
from app.fundamental.calculators.valuation import calculate_valuation

__all__ = [
    "AnomalySeverity",
    "CALCULATION_VERSION",
    "CalculatedMetric",
    "DataQualityReport",
    "FactInput",
    "FinancialAnomalyFlag",
    "FundamentalAnalysisResult",
    "FundamentalCalculationEngine",
    "MetricStatus",
    "PeriodFactBundle",
    "build_ttm_bundle",
    "calculate_cash_flow",
    "calculate_earnings_quality",
    "calculate_efficiency",
    "calculate_growth",
    "calculate_leverage",
    "calculate_liquidity",
    "calculate_profitability",
    "calculate_valuation",
    "detect_financial_anomalies",
    "safe_divide",
    "validate_and_build_period_bundles",
]
