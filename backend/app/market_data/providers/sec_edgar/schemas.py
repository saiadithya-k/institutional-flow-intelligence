"""Typed Pydantic schemas for SEC EDGAR submissions, XBRL, and ownership filings."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class SecSubmissionTicker(BaseModel):
    ticker: str
    exchange: str = "UNKNOWN"


class SecSubmissionCompany(BaseModel):
    cik: str
    company_name: str
    sic: str | None = None
    sic_description: str | None = None
    fiscal_year_end: str | None = None
    state_of_incorporation: str | None = None
    entity_type: str | None = None
    tickers: list[SecSubmissionTicker] = Field(default_factory=list)
    former_names: list[dict[str, Any]] = Field(default_factory=list)
    historical_files: list[str] = Field(default_factory=list)
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class SecSubmissionFiling(BaseModel):
    accession_number: str
    cik: str
    form_type: str
    filing_date: date
    report_date: date | None = None
    accepted_at: datetime | None = None
    primary_document: str | None = None
    primary_doc_description: str | None = None
    filing_size: int | None = None
    file_number: str | None = None
    items: list[str] = Field(default_factory=list)
    is_amendment: bool = False
    filing_url: str


class SecXbrlFactItem(BaseModel):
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
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class Sec13FHoldingItem(BaseModel):
    issuer_name: str
    title_of_class: str
    cusip: str
    figi: str | None = None
    value_reported: Decimal
    value_units: str = "USD_AS_REPORTED"
    shares_or_principal: Decimal
    amount_type: str = "SH"
    put_call: str | None = None
    investment_discretion: str | None = None
    other_manager: str | None = None
    voting_sole: Decimal | None = None
    voting_shared: Decimal | None = None
    voting_none: Decimal | None = None


class Sec13DGDisclosureItem(BaseModel):
    disclosure_type: str
    reporting_entity_name: str
    reporting_entity_cik: str | None = None
    issuer_name: str | None = None
    issuer_cik: str | None = None
    cusip: str | None = None
    security_class: str | None = None
    aggregate_shares: Decimal | None = None
    ownership_percentage: Decimal | None = None
    event_date: date | None = None
    amendment_number: str | None = None
    extraction_status: str = "PARSED"


class SecForm4TransactionItem(BaseModel):
    issuer_cik: str
    issuer_name: str | None = None
    reporting_owner_cik: str | None = None
    reporting_owner_name: str
    relationship: dict[str, Any] = Field(default_factory=dict)
    transaction_date: date | None = None
    transaction_code: str
    security_title: str
    shares: Decimal | None = None
    price_per_share: Decimal | None = None
    shares_owned_after: Decimal | None = None
    direct_or_indirect: str = "D"
    is_derivative: bool = False

