"""Constants and curated initial series catalogue for FRED API v1."""

FRED_PROVIDER_CODE = "fred"

CURATED_FRED_SERIES: dict[str, dict[str, str]] = {
    "DFF": {"category": "MONETARY_POLICY", "label": "Effective Federal Funds Rate"},
    "FEDFUNDS": {"category": "MONETARY_POLICY", "label": "Federal Funds Rate"},
    "CPIAUCSL": {"category": "INFLATION", "label": "Consumer Price Index for All Urban Consumers"},
    "PCEPI": {"category": "INFLATION", "label": "Personal Consumption Expenditures Price Index"},
    "UNRATE": {"category": "EMPLOYMENT", "label": "Unemployment Rate"},
    "PAYEMS": {"category": "EMPLOYMENT", "label": "All Employees, Total Nonfarm"},
    "DGS2": {"category": "TREASURY", "label": "2-Year Treasury Constant Maturity Rate"},
    "DGS10": {"category": "TREASURY", "label": "10-Year Treasury Constant Maturity Rate"},
    "T10Y2Y": {"category": "TREASURY", "label": "10-Year Minus 2-Year Treasury Spread"},
    "GDPC1": {"category": "GDP", "label": "Real Gross Domestic Product"},
    "M2SL": {"category": "MONEY_SUPPLY", "label": "M2 Money Stock"},
}

