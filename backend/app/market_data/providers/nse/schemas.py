"""Provider-independent schemas for NSE/BSE public corporate disclosures."""

from datetime import date, datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class ExchangeAvailabilityReport(BaseModel):
    """Records live endpoint accessibility and any anti-bot/rate-limit limitations."""

    source_code: str
    exchange_code: str
    endpoint: str
    available: bool
    status_code: int | None = None
    limitation_reason: str | None = None
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExchangeDisclosureItem(BaseModel):
    """Normalized raw disclosure/announcement/filing record from NSE or BSE."""

    exchange_code: str
    symbol: str
    scrip_code: str | None = None
    isin: str | None = None
    company_name: str | None = None
    filing_type: str
    document_identifier: str
    title: str
    publication_date: date
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_url: str
    source_name: str
    document_hash: str | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)

