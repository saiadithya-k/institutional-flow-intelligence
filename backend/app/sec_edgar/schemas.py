"""Pydantic API schemas for SEC EDGAR endpoints."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SecTickerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticker: str
    exchange: str
    is_active: bool


class SecCompanyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    cik: str
    company_name: str
    sic: str | None = None
    sic_description: str | None = None
    fiscal_year_end: str | None = None
    state_of_incorporation: str | None = None
    entity_type: str | None = None
    tickers: list[SecTickerResponse] = Field(default_factory=list)
    last_seen_at: datetime


class SecFilingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    accession_number: str
    cik: str
    form_type: str
    filing_date: date
    report_date: date | None = None
    accepted_at: datetime | None = None
    primary_document: str | None = None
    is_amendment: bool
    filing_url: str
    ingestion_timestamp: datetime


class SecFilingDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    accession_number: str
    document_name: str
    document_type: str
    document_url: str
    extraction_status: str
    extraction_error: str | None = None
    downloaded_at: datetime | None = None


class SecXbrlFactResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    cik: str
    accession_number: str
    taxonomy: str
    concept: str
    label: str | None = None
    unit: str
    period_key: str
    value: Decimal
    start_date: date | None = None
    end_date: date | None = None
    filed_date: date
    fiscal_year: int | None = None
    fiscal_period: str | None = None
    frame: str | None = None
    is_restated: bool


class Sec13FHoldingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    accession_number: str
    manager_cik: str
    manager_name: str
    report_period: date
    filing_date: date
    issuer_name: str
    title_of_class: str
    cusip: str
    figi: str | None = None
    value_reported: Decimal
    value_units: str
    shares_or_principal: Decimal
    amount_type: str
    put_call: str | None = None
    is_amendment: bool
    evidence_class: str = "PERIODIC_13F_DISCLOSED_HOLDINGS"


class SecOwnershipDisclosureResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    accession_number: str
    disclosure_type: str
    issuer_cik: str | None = None
    issuer_name: str | None = None
    cusip: str | None = None
    reporting_entity_cik: str | None = None
    reporting_entity_name: str
    aggregate_shares: Decimal | None = None
    ownership_percentage: Decimal | None = None
    filing_date: date
    is_amendment: bool
    extraction_status: str
    source_url: str


class SecInsiderTransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    accession_number: str
    issuer_cik: str
    issuer_name: str | None = None
    reporting_owner_cik: str | None = None
    reporting_owner_name: str
    relationship: dict[str, Any]
    transaction_date: date | None = None
    transaction_code: str
    security_title: str
    shares: Decimal | None = None
    price_per_share: Decimal | None = None
    shares_owned_after: Decimal | None = None
    direct_or_indirect: str
    is_derivative: bool
    filing_date: date
    evidence_class: str = "FORM4_INSIDER_TRANSACTION"


class SecSyncRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    provider_code: str
    sync_type: str
    cik: str | None = None
    form_types: list[str]
    status: str
    records_received: int
    records_inserted: int
    records_updated: int
    records_rejected: int
    started_at: datetime
    completed_at: datetime | None = None
    error_summary: str | None = None


class SecCompanySyncRequest(BaseModel):
    limit: int = Field(default=100, ge=1, le=5000)


class SecFilingsSyncRequest(BaseModel):
    ciks: list[str] = Field(min_length=1, max_length=25)
    form_types: list[str] | None = None
    include_historical_files: bool = False
    sync_xbrl: bool = True
    xbrl_concepts: list[str] | None = None


class SecOwnershipSyncRequest(BaseModel):
    cik: str = Field(min_length=1, max_length=16)
    form_types: list[str] | None = None
    max_filings: int = Field(default=10, ge=1, le=100)

