"""Contracts for stock intelligence reports."""

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class SpecialistRole(StrEnum):
    """The research roles already defined in M3.1, plus institutional activity."""

    FINANCIAL_STATEMENT = "financial_statement"
    VALUATION_CAPITAL = "valuation_capital"
    BUSINESS_MOAT = "business_moat"
    OWNERSHIP_GOVERNANCE = "ownership_governance"
    FORENSIC_RISK = "forensic_risk"
    MATERIAL_NEWS = "material_news"
    PEER_COMPETITIVE = "peer_competitive"
    MACRO_SECTOR = "macro_sector"
    INSTITUTIONAL_ACTIVITY = "institutional_activity"


class Stance(StrEnum):
    FAVOURABLE = "FAVOURABLE"
    NEUTRAL = "NEUTRAL"
    UNFAVOURABLE = "UNFAVOURABLE"
    NO_OPINION = "NO_OPINION"


class Verdict(StrEnum):
    """A summary of the evidence, not a recommendation to buy or sell."""

    FAVOURABLE = "FAVOURABLE"
    MIXED = "MIXED"
    UNFAVOURABLE = "UNFAVOURABLE"
    NOT_ENOUGH_EVIDENCE = "NOT_ENOUGH_EVIDENCE"


class EvidenceKind(StrEnum):
    REPORTED = "REPORTED"  # Stated in a company or exchange filing.
    MEASURED = "MEASURED"  # Calculated from reported or market data.
    INFERRED = "INFERRED"  # A pattern that suggests something but does not prove it.


class EvidencePoint(BaseModel):
    text: str
    effect: float  # From -max_effect (against) to +max_effect (for).
    max_effect: float
    kind: EvidenceKind
    source: str
    as_of: str | None = None
    url: str | None = None


class SpecialistFinding(BaseModel):
    role: SpecialistRole
    title: str
    stance: Stance
    score: float | None = None  # -100 to 100
    confidence: float = 0.0  # 0 to 100
    points: list[EvidencePoint] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)


class Conflict(BaseModel):
    favourable: SpecialistRole
    unfavourable: SpecialistRole
    explanation: str


class ThesisChange(BaseModel):
    previous_report_id: UUID
    previous_at: datetime
    previous_verdict: Verdict
    previous_score: float | None = None
    changes: list[str] = Field(default_factory=list)


class Narrative(BaseModel):
    text: str | None = None
    model: str | None = None
    note: str


class IntelligenceReport(BaseModel):
    report_id: UUID
    instrument_id: int
    symbol: str
    exchange: str
    market: str
    name: str | None = None
    sector: str | None = None
    verdict: Verdict
    score: float | None = None
    confidence: float
    coverage: float  # Share of the specialists' total weight that had enough evidence.
    summary: str
    specialists: list[SpecialistFinding]
    conflicts: list[Conflict] = Field(default_factory=list)
    dissent: str | None = None
    red_flags: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    key_metrics: dict[str, float] = Field(default_factory=dict)
    thesis_change: ThesisChange | None = None
    narrative: Narrative | None = None
    rules_version: str
    created_at: datetime
    checked_at: datetime
    notice: str = (
        "This report applies fixed rules to stored evidence. It is not financial advice or a price forecast."
    )


class ReportHistoryItem(BaseModel):
    report_id: UUID
    verdict: Verdict
    score: float | None
    confidence: float
    coverage: float
    changes: list[str]
    created_at: datetime


class StockSummary(BaseModel):
    instrument_key: str
    symbol: str
    exchange: str
    market: str
    report: dict[str, Any] | None = None
