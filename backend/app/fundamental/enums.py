"""Domain enums for M3.1 Fundamental Intelligence Data Foundation."""

from enum import Enum


class PeriodType(str, Enum):
    ANNUAL = "ANNUAL"
    QUARTERLY = "QUARTERLY"
    HALF_YEARLY = "HALF_YEARLY"
    TTM = "TTM"


class AccountingScope(str, Enum):
    CONSOLIDATED = "CONSOLIDATED"
    STANDALONE = "STANDALONE"


class FilingType(str, Enum):
    ANNUAL_REPORT = "ANNUAL_REPORT"
    QUARTERLY_RESULT = "QUARTERLY_RESULT"
    FINANCIAL_RESULTS = "FINANCIAL_RESULTS"
    SHAREHOLDING_PATTERN = "SHAREHOLDING_PATTERN"
    CORPORATE_ANNOUNCEMENT = "CORPORATE_ANNOUNCEMENT"
    CORPORATE_ACTION = "CORPORATE_ACTION"
    INVESTOR_PRESENTATION = "INVESTOR_PRESENTATION"
    EXCHANGE_FILING = "EXCHANGE_FILING"


class ExtractionStatus(str, Enum):
    PENDING = "PENDING"
    EXTRACTED = "EXTRACTED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    UNSUPPORTED = "UNSUPPORTED"


class VerificationStatus(str, Enum):
    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"
    DISPUTED = "DISPUTED"
    RESTATED = "RESTATED"
    STALE = "STALE"


class FactRevisionStatus(str, Enum):
    ORIGINAL = "ORIGINAL"
    RESTATED = "RESTATED"
    SUPERSEDED = "SUPERSEDED"


class FundamentalResearchRunState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class FundamentalSpecialistRole(str, Enum):
    """Eight independent specialist research agents (distinct from Permanent Jury)."""

    FINANCIAL_STATEMENT = "financial_statement"
    VALUATION_CAPITAL = "valuation_capital"
    OWNERSHIP_GOVERNANCE = "ownership_governance"
    MACRO_SECTOR = "macro_sector"
    BUSINESS_MOAT = "business_moat"
    MATERIAL_NEWS = "material_news"
    FORENSIC_RISK = "forensic_risk"
    PEER_COMPETITIVE = "peer_competitive"


class FundamentalJuryRole(str, Enum):
    """Separate Permanent Jury role per stock (not counted among the 8 specialists)."""

    PERMANENT_JURY = "permanent_jury"
