"""SQLAlchemy 2.x models for SEC EDGAR companies, filings, XBRL facts, and ownership disclosures."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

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


class SecCompany(Base):
    """SEC registrant company master keyed by 10-digit zero-padded CIK."""

    __tablename__ = "sec_companies"

    cik: Mapped[str] = mapped_column(String(10), primary_key=True)
    company_name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    sic: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sic_description: Mapped[str | None] = mapped_column(String(256), nullable=True)
    fiscal_year_end: Mapped[str | None] = mapped_column(String(8), nullable=True)
    state_of_incorporation: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    former_names: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
        server_default=func.now(),
    )

    tickers: Mapped[list["SecCompanyTicker"]] = relationship(
        back_populates="company", cascade="all, delete-orphan", lazy="selectin"
    )


class SecCompanyTicker(Base):
    """Exchange-scoped ticker mappings for SEC registrants (supports multiple/historical tickers)."""

    __tablename__ = "sec_company_tickers"
    __table_args__ = (
        UniqueConstraint("cik", "ticker", "exchange", name="uq_sec_company_ticker_exchange"),
        Index("ix_sec_company_tickers_ticker", "ticker"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cik: Mapped[str] = mapped_column(
        ForeignKey("sec_companies.cik", ondelete="CASCADE"), nullable=False, index=True
    )
    ticker: Mapped[str] = mapped_column(String(32), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False, default="UNKNOWN")
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    company: Mapped["SecCompany"] = relationship(back_populates="tickers")


class SecFiling(Base):
    """SEC filing metadata keyed by original dashed accession number."""

    __tablename__ = "sec_filings"
    __table_args__ = (
        Index("ix_sec_filings_cik_form_date", "cik", "form_type", "filing_date"),
    )

    accession_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    cik: Mapped[str] = mapped_column(
        ForeignKey("sec_companies.cik", ondelete="RESTRICT"), nullable=False, index=True
    )
    form_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    filing_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    report_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    primary_document: Mapped[str | None] = mapped_column(String(256), nullable=True)
    primary_doc_description: Mapped[str | None] = mapped_column(String(512), nullable=True)
    filing_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    file_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    items: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    is_amendment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    amends_accession_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    filing_url: Mapped[str] = mapped_column(String(512), nullable=False)
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    ingestion_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        onupdate=_utc_now,
        server_default=func.now(),
    )


class SecFilingDocument(Base):
    """Tracks selected filing documents and their extraction status."""

    __tablename__ = "sec_filing_documents"
    __table_args__ = (
        UniqueConstraint("accession_number", "document_name", name="uq_sec_filing_doc_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    accession_number: Mapped[str] = mapped_column(
        ForeignKey("sec_filings.accession_number", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_name: Mapped[str] = mapped_column(String(256), nullable=False)
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    document_url: Mapped[str] = mapped_column(String(512), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    extraction_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING"
    )
    extraction_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    downloaded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )


class SecXbrlFact(Base):
    """XBRL company fact preserving taxonomy, concept, unit, period, and accession provenance."""

    __tablename__ = "sec_xbrl_facts"
    __table_args__ = (
        UniqueConstraint(
            "cik",
            "accession_number",
            "taxonomy",
            "concept",
            "unit",
            "period_key",
            name="uq_sec_xbrl_fact_identity",
        ),
        Index("ix_sec_xbrl_cik_tax_concept", "cik", "taxonomy", "concept"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cik: Mapped[str] = mapped_column(
        ForeignKey("sec_companies.cik", ondelete="RESTRICT"), nullable=False, index=True
    )
    accession_number: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    taxonomy: Mapped[str] = mapped_column(String(64), nullable=False)
    concept: Mapped[str] = mapped_column(String(128), nullable=False)
    label: Mapped[str | None] = mapped_column(String(256), nullable=True)
    unit: Mapped[str] = mapped_column(String(64), nullable=False)
    period_key: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(28, 6), nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    filed_date: Mapped[date] = mapped_column(Date, nullable=False)
    fiscal_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fiscal_period: Mapped[str | None] = mapped_column(String(16), nullable=True)
    frame: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_restated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    ingestion_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )


class SecOwnershipDisclosure(Base):
    """Beneficial ownership disclosures (Schedule 13D/13G) and 13F filing summaries."""

    __tablename__ = "sec_ownership_disclosures"
    __table_args__ = (
        UniqueConstraint(
            "accession_number",
            "disclosure_type",
            "reporting_entity_name",
            name="uq_sec_ownership_accession_entity",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    accession_number: Mapped[str] = mapped_column(
        ForeignKey("sec_filings.accession_number", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    disclosure_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    issuer_cik: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)
    issuer_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    cusip: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    reporting_entity_cik: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reporting_entity_name: Mapped[str] = mapped_column(String(256), nullable=False)
    security_class: Mapped[str | None] = mapped_column(String(128), nullable=True)
    aggregate_shares: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    ownership_percentage: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    event_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    filing_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    report_period: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_amendment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    amendment_number: Mapped[str | None] = mapped_column(String(16), nullable=True)
    extraction_status: Mapped[str] = mapped_column(String(32), nullable=False, default="PARSED")
    source_url: Mapped[str] = mapped_column(String(512), nullable=False)
    extracted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )


class Sec13FHolding(Base):
    """Periodic Form 13F institutional manager holdings snapshot (not live order flow)."""

    __tablename__ = "sec_13f_holdings"
    __table_args__ = (
        Index("ix_sec_13f_manager_period", "manager_cik", "report_period"),
        Index("ix_sec_13f_cusip_period", "cusip", "report_period"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    accession_number: Mapped[str] = mapped_column(
        ForeignKey("sec_filings.accession_number", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    manager_cik: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    manager_name: Mapped[str] = mapped_column(String(256), nullable=False)
    report_period: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    filing_date: Mapped[date] = mapped_column(Date, nullable=False)
    issuer_name: Mapped[str] = mapped_column(String(256), nullable=False)
    title_of_class: Mapped[str] = mapped_column(String(128), nullable=False)
    cusip: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    figi: Mapped[str | None] = mapped_column(String(16), nullable=True)
    value_reported: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    value_units: Mapped[str] = mapped_column(
        String(32), nullable=False, default="USD_AS_REPORTED"
    )
    shares_or_principal: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    amount_type: Mapped[str] = mapped_column(String(16), nullable=False, default="SH")
    put_call: Mapped[str | None] = mapped_column(String(16), nullable=True)
    investment_discretion: Mapped[str | None] = mapped_column(String(32), nullable=True)
    other_manager: Mapped[str | None] = mapped_column(String(64), nullable=True)
    voting_sole: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    voting_shared: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    voting_none: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    is_amendment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    extracted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )


class SecInsiderTransaction(Base):
    """Form 4 corporate insider transaction record (distinct from 13F institutional holdings)."""

    __tablename__ = "sec_insider_transactions"
    __table_args__ = (
        Index("ix_sec_form4_issuer_date", "issuer_cik", "transaction_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    accession_number: Mapped[str] = mapped_column(
        ForeignKey("sec_filings.accession_number", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    issuer_cik: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    issuer_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    reporting_owner_cik: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reporting_owner_name: Mapped[str] = mapped_column(String(256), nullable=False)
    relationship: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    transaction_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    transaction_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    security_title: Mapped[str] = mapped_column(String(256), nullable=False)
    shares: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    price_per_share: Mapped[Decimal | None] = mapped_column(Numeric(24, 6), nullable=True)
    shares_owned_after: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    direct_or_indirect: Mapped[str] = mapped_column(String(8), nullable=False, default="D")
    is_derivative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    filing_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    extracted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )


class SecFilingIngestionRun(Base):
    """Audit and statistics record for SEC EDGAR synchronization runs."""

    __tablename__ = "sec_filing_ingestion_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider_code: Mapped[str] = mapped_column(
        String(64), nullable=False, default="sec_edgar", index=True
    )
    sync_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    cik: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)
    form_types: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    records_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSON, nullable=False, default=dict
    )

