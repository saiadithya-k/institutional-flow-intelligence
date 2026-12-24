"""Pydantic v2 contracts for M3.1 Fundamental Intelligence Data Foundation."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator

from app.entitlements.enums import DataAccessScope, DataClassification
from app.fundamental.enums import (
    AccountingScope,
    ExtractionStatus,
    FactRevisionStatus,
    FilingType,
    FundamentalJuryRole,
    FundamentalResearchRunState,
    FundamentalSpecialistRole,
    PeriodType,
    VerificationStatus,
)


class FundamentalSourceSchema(BaseModel):
    id: int | None = None
    source_code: str
    source_name: str
    source_type: str = "EXCHANGE_DISCLOSURE"
    base_url: str
    is_free_tier: bool = True
    availability_status: str = "AVAILABLE"
    access_notes: str | None = None
    last_checked_at: datetime | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class FundamentalCompanySchema(BaseModel):
    id: int | None = None
    instrument_id: int
    isin: str | None = None
    cin: str | None = None
    nse_symbol: str | None = None
    bse_scrip_code: str | None = None
    company_name: str
    sector: str | None = None
    industry: str | None = None
    currency: str = "INR"
    fiscal_year_end_month: int = Field(default=3, ge=1, le=12)
    data_classification: DataClassification = DataClassification.PUBLIC
    access_scope: DataAccessScope = DataAccessScope.TEAM
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class FundamentalFilingSchema(BaseModel):
    id: int | None = None
    company_id: int
    instrument_id: int
    source_id: int
    filing_type: FilingType
    exchange_code: str
    document_identifier: str
    title: str
    publication_date: date
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_url: str
    source_name: str
    document_hash: str | None = None
    extraction_status: ExtractionStatus = ExtractionStatus.PENDING
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class FundamentalFilingDocumentSchema(BaseModel):
    id: int | None = None
    filing_id: int
    document_name: str
    document_type: str
    source_url: str
    document_hash: str | None = None
    page_count: int | None = Field(default=None, ge=1)
    relevant_section: str | None = None
    extraction_status: ExtractionStatus = ExtractionStatus.PENDING
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class FundamentalFinancialPeriodSchema(BaseModel):
    id: int | None = None
    company_id: int
    instrument_id: int
    period_type: PeriodType
    financial_year: str
    fiscal_quarter: str
    period_start: date
    period_end: date
    accounting_scope: AccountingScope
    currency: str = "INR"
    source_filing_id: int

    @model_validator(mode="after")
    def _validate_dates(self) -> "FundamentalFinancialPeriodSchema":
        if self.period_start > self.period_end:
            raise ValueError("period_start must not be after period_end.")
        if self.period_type == PeriodType.QUARTERLY and self.fiscal_quarter not in {"Q1", "Q2", "Q3", "Q4"}:
            raise ValueError("QUARTERLY period requires fiscal_quarter in {Q1, Q2, Q3, Q4}.")
        return self


class FundamentalFinancialFactSchema(BaseModel):
    id: int | None = None
    period_id: int
    instrument_id: int
    concept: str
    label: str | None = None
    period_type: PeriodType
    financial_year: str
    period_start: date
    period_end: date
    value: Decimal
    currency: str = "INR"
    unit: str = "INR_CRORES"
    accounting_scope: AccountingScope
    source_filing_id: int
    revision_status: FactRevisionStatus = FactRevisionStatus.ORIGINAL
    revision_number: int = Field(default=1, ge=1)
    supersedes_fact_id: int | None = None
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    publication_date: date
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    relevant_section: str | None = None
    source_url: str
    source_name: str
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_period(self) -> "FundamentalFinancialFactSchema":
        if self.period_start > self.period_end:
            raise ValueError("period_start must not be after period_end.")
        return self


class FundamentalShareholdingSnapshotSchema(BaseModel):
    id: int | None = None
    company_id: int
    instrument_id: int
    source_filing_id: int
    as_of_date: date
    quarter_label: str
    promoter_pct: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    promoter_pledge_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    fii_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    dii_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    public_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    other_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    total_shares: int | None = Field(default=None, ge=0)
    source_url: str
    source_name: str
    publication_date: date
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_sum(self) -> "FundamentalShareholdingSnapshotSchema":
        total = self.promoter_pct + (self.public_pct or Decimal("0")) + (self.other_pct or Decimal("0"))
        if total > Decimal("100.5"):
            raise ValueError(f"Shareholding percentages exceed 100%: {total}")
        return self


class FundamentalMaterialEventSchema(BaseModel):
    id: int | None = None
    company_id: int
    instrument_id: int
    source_filing_id: int | None = None
    event_category: str
    headline: str
    summary: str | None = None
    publication_date: date
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_url: str
    source_name: str
    document_identifier: str
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    is_material: bool = True
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class FundamentalResearchRunSchema(BaseModel):
    id: int | None = None
    run_id: UUID = Field(default_factory=uuid4)
    instrument_id: int
    trigger_source: str = "manual"
    state: FundamentalResearchRunState = FundamentalResearchRunState.PENDING
    specialist_roles: list[FundamentalSpecialistRole] = Field(
        default_factory=lambda: list(FundamentalSpecialistRole)
    )
    jury_role: FundamentalJuryRole = FundamentalJuryRole.PERMANENT_JURY
    data_classification: DataClassification = DataClassification.PUBLIC
    access_scope: DataAccessScope = DataAccessScope.TEAM
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_message: str | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
