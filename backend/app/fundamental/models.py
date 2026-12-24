"""SQLAlchemy 2.x ORM models for M3.1 Fundamental Intelligence Data Foundation."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class FundamentalSource(Base):
    """Registered fundamental data source with availability and cost metadata."""

    __tablename__ = "fundamental_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False, default="EXCHANGE_DISCLOSURE")
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    is_free_tier: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    availability_status: Mapped[str] = mapped_column(String(32), nullable=False, default="AVAILABLE")
    access_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FundamentalCompany(Base):
    """Company fundamental profile strictly linked to existing instruments.id."""

    __tablename__ = "fundamental_companies"
    __table_args__ = (
        UniqueConstraint("instrument_id", name="uq_fundamental_companies_instrument_id"),
        Index("ix_fundamental_companies_isin", "isin"),
        Index("ix_fundamental_companies_nse_symbol", "nse_symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False
    )
    isin: Mapped[str | None] = mapped_column(String(12), nullable=True)
    cin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    nse_symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    bse_scrip_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    company_name: Mapped[str] = mapped_column(String(256), nullable=False)
    sector: Mapped[str | None] = mapped_column(String(128), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(128), nullable=True)
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="INR")
    fiscal_year_end_month: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False, default="PUBLIC")
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="TEAM")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=_utc_now, nullable=False
    )

    filings: Mapped[list["FundamentalFiling"]] = relationship(back_populates="company")


class FundamentalFiling(Base):
    """Source filing / disclosure metadata with duplicate prevention and provenance."""

    __tablename__ = "fundamental_filings"
    __table_args__ = (
        UniqueConstraint("source_id", "document_identifier", name="uq_fundamental_filing_src_doc"),
        Index("ix_fundamental_filings_inst_pub", "instrument_id", "publication_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_sources.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    filing_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    exchange_code: Mapped[str] = mapped_column(String(32), nullable=False)
    document_identifier: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    publication_date: Mapped[date] = mapped_column(Date, nullable=False)
    retrieval_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_url: Mapped[str] = mapped_column(String(512), nullable=False)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False)
    document_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    extraction_status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNVERIFIED")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    company: Mapped["FundamentalCompany"] = relationship(back_populates="filings")
    documents: Mapped[list["FundamentalFilingDocument"]] = relationship(
        back_populates="filing", cascade="all, delete-orphan"
    )


class FundamentalFilingDocument(Base):
    """Individual attachment or section document linked to a FundamentalFiling."""

    __tablename__ = "fundamental_filing_documents"
    __table_args__ = (
        UniqueConstraint("filing_id", "document_name", name="uq_fundamental_filing_doc_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filing_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_filings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_name: Mapped[str] = mapped_column(String(256), nullable=False)
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str] = mapped_column(String(512), nullable=False)
    document_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    relevant_section: Mapped[str | None] = mapped_column(String(256), nullable=True)
    extraction_status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNVERIFIED")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    filing: Mapped["FundamentalFiling"] = relationship(back_populates="documents")


class FundamentalFinancialPeriod(Base):
    """Reporting period (annual/quarterly, consolidated/standalone) for a company."""

    __tablename__ = "fundamental_financial_periods"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "period_type",
            "financial_year",
            "fiscal_quarter",
            "accounting_scope",
            name="uq_fundamental_period_identity",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    period_type: Mapped[str] = mapped_column(String(24), nullable=False)
    financial_year: Mapped[str] = mapped_column(String(16), nullable=False)
    fiscal_quarter: Mapped[str] = mapped_column(String(8), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    accounting_scope: Mapped[str] = mapped_column(String(24), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="INR")
    source_filing_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_filings.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FundamentalFinancialFact(Base):
    """Normalized financial fact with non-destructive revision tracking and provenance."""

    __tablename__ = "fundamental_financial_facts"
    __table_args__ = (
        UniqueConstraint(
            "period_id",
            "concept",
            "accounting_scope",
            "revision_number",
            name="uq_fundamental_fact_revision",
        ),
        Index("ix_fundamental_facts_inst_concept", "instrument_id", "concept", "period_end"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    period_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_financial_periods.id", ondelete="CASCADE"), nullable=False, index=True
    )
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    concept: Mapped[str] = mapped_column(String(128), nullable=False)
    label: Mapped[str | None] = mapped_column(String(256), nullable=True)
    period_type: Mapped[str] = mapped_column(String(24), nullable=False)
    financial_year: Mapped[str] = mapped_column(String(16), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(28, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="INR")
    unit: Mapped[str] = mapped_column(String(32), nullable=False, default="INR_CRORES")
    accounting_scope: Mapped[str] = mapped_column(String(24), nullable=False)
    source_filing_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_filings.id", ondelete="RESTRICT"), nullable=False
    )
    revision_status: Mapped[str] = mapped_column(String(24), nullable=False, default="ORIGINAL")
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    supersedes_fact_id: Mapped[int | None] = mapped_column(
        ForeignKey("fundamental_financial_facts.id", ondelete="SET NULL"), nullable=True
    )
    retrieval_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    publication_date: Mapped[date] = mapped_column(Date, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNVERIFIED")
    relevant_section: Mapped[str | None] = mapped_column(String(256), nullable=True)
    source_url: Mapped[str] = mapped_column(String(512), nullable=False)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FundamentalShareholdingSnapshot(Base):
    """Quarterly shareholding breakdown including promoter pledge and institutional stakes."""

    __tablename__ = "fundamental_shareholding_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "as_of_date",
            "source_filing_id",
            name="uq_fundamental_shareholding_snap",
        ),
        Index("ix_fundamental_shareholding_inst_date", "instrument_id", "as_of_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_filing_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_filings.id", ondelete="RESTRICT"), nullable=False
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    quarter_label: Mapped[str] = mapped_column(String(24), nullable=False)
    promoter_pct: Mapped[Decimal] = mapped_column(Numeric(8, 4), nullable=False)
    promoter_pledge_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    fii_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    dii_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    public_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    other_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    total_shares: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_url: Mapped[str] = mapped_column(String(512), nullable=False)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False)
    publication_date: Mapped[date] = mapped_column(Date, nullable=False)
    retrieval_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNVERIFIED")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FundamentalMaterialEvent(Base):
    """Corporate announcements, actions, and material-news disclosures with provenance."""

    __tablename__ = "fundamental_material_events"
    __table_args__ = (
        UniqueConstraint("company_id", "document_identifier", name="uq_fundamental_event_doc"),
        Index("ix_fundamental_events_inst_pub", "instrument_id", "publication_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_filing_id: Mapped[int | None] = mapped_column(
        ForeignKey("fundamental_filings.id", ondelete="SET NULL"), nullable=True
    )
    event_category: Mapped[str] = mapped_column(String(64), nullable=False)
    headline: Mapped[str] = mapped_column(String(512), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    publication_date: Mapped[date] = mapped_column(Date, nullable=False)
    retrieval_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_url: Mapped[str] = mapped_column(String(512), nullable=False)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False)
    document_identifier: Mapped[str] = mapped_column(String(128), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNVERIFIED")
    is_material: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FundamentalResearchRun(Base):
    """Tracks M3 research run contracts across 8 specialist agents plus separate Permanent Jury."""

    __tablename__ = "fundamental_research_runs"
    __table_args__ = (
        Index("ix_fundamental_runs_inst_state", "instrument_id", "state"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(nullable=False, unique=True)
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False
    )
    trigger_source: Mapped[str] = mapped_column(String(64), nullable=False, default="manual")
    state: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    specialist_roles: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    jury_role: Mapped[str] = mapped_column(String(32), nullable=False, default="permanent_jury")
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False, default="PUBLIC")
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="TEAM")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
