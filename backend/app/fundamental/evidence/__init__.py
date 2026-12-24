"""M3.3 Evidence Intelligence package."""

from app.fundamental.evidence.enums import (
    DocumentFormat,
    EvidenceSectionCategory,
    EvidenceVerificationState,
    ExtractionMethod,
)
from app.fundamental.evidence.extractors import (
    extract_html,
    extract_pdf,
    extract_plain_text,
    extract_structured_fields,
)
from app.fundamental.evidence.schemas import (
    DocumentExtractionResult,
    EvidenceAuditEntry,
    EvidenceReconciliationResult,
    ExtractedEvidenceField,
    ExtractedPageText,
    ExtractedTable,
    IngestedDocumentRecord,
)
from app.fundamental.evidence.service import EvidenceIntelligenceService
from app.fundamental.evidence.verification import EvidenceVerificationEngine

__all__ = [
    "DocumentExtractionResult",
    "DocumentFormat",
    "EvidenceAuditEntry",
    "EvidenceIntelligenceService",
    "EvidenceReconciliationResult",
    "EvidenceSectionCategory",
    "EvidenceVerificationEngine",
    "EvidenceVerificationState",
    "ExtractedEvidenceField",
    "ExtractedPageText",
    "ExtractedTable",
    "ExtractionMethod",
    "IngestedDocumentRecord",
    "extract_html",
    "extract_pdf",
    "extract_plain_text",
    "extract_structured_fields",
]
