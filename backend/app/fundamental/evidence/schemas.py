"""Pydantic v2 contracts for M3.3 Evidence Intelligence."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataAccessScope, DataClassification
from app.fundamental.enums import ExtractionStatus
from app.fundamental.evidence.enums import (
    DocumentFormat,
    EvidenceSectionCategory,
    EvidenceVerificationState,
    ExtractionMethod,
)


class IngestedDocumentRecord(BaseModel):
    document_id: UUID = Field(default_factory=uuid4)
    instrument_id: int
    provider_code: str = "NSE_BSE_PUBLIC"
    document_name: str
    document_format: DocumentFormat
    source_url: str
    source_name: str
    publication_date: date
    retrieval_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    content_hash: str
    version: int = 1
    raw_reference: str
    extraction_status: ExtractionStatus = ExtractionStatus.PENDING
    extraction_error: str | None = None
    access_scope: DataAccessScope = DataAccessScope.TEAM
    data_classification: DataClassification = DataClassification.PUBLIC
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExtractedTable(BaseModel):
    table_index: int
    page_or_section: str
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)


class ExtractedPageText(BaseModel):
    page_number: int = Field(ge=1)
    section_name: str = "Document Body"
    text: str


class ExtractedEvidenceField(BaseModel):
    field_id: UUID = Field(default_factory=uuid4)
    category: EvidenceSectionCategory
    concept: str
    extracted_value: str
    numeric_value: Decimal | None = None
    original_text_or_table_ref: str
    document_id: UUID
    page_or_section: str
    reporting_period: str | None = None
    unit: str | None = None
    currency: str | None = None
    extraction_method: ExtractionMethod
    extraction_confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    verification_status: EvidenceVerificationState = EvidenceVerificationState.EXTRACTED


class DocumentExtractionResult(BaseModel):
    document: IngestedDocumentRecord
    pages: list[ExtractedPageText] = Field(default_factory=list)
    tables: list[ExtractedTable] = Field(default_factory=list)
    fields: list[ExtractedEvidenceField] = Field(default_factory=list)


class EvidenceAuditEntry(BaseModel):
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    action: str
    actor: str
    previous_state: EvidenceVerificationState | None = None
    new_state: EvidenceVerificationState
    note: str


class EvidenceReconciliationResult(BaseModel):
    concept: str
    reporting_period: str | None = None
    status: EvidenceVerificationState
    sources_compared: int
    values_by_document: dict[str, str] = Field(default_factory=dict)
    conflicting_values: bool = False
    is_restatement: bool = False
    resolution_note: str
    audit_trail: list[EvidenceAuditEntry] = Field(default_factory=list)
