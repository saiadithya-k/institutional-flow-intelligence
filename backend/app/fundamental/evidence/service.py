"""EvidenceIntelligenceService coordinating ingestion, extraction, reconciliation, and events."""

from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
from typing import Any
from uuid import UUID, uuid4

from app.agent_framework.events import EventType, STREAM_NAMES
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.fundamental.enums import ExtractionStatus
from app.fundamental.evidence.enums import DocumentFormat, EvidenceVerificationState
from app.fundamental.evidence.extractors import (
    extract_html,
    extract_pdf,
    extract_plain_text,
    extract_structured_fields,
)
from app.fundamental.evidence.schemas import (
    DocumentExtractionResult,
    EvidenceReconciliationResult,
    ExtractedEvidenceField,
    IngestedDocumentRecord,
)
from app.fundamental.evidence.verification import EvidenceVerificationEngine


class EvidenceIntelligenceService:
    """Manages document ingestion, extraction, provenance, reconciliation, and events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        event_backbone: EventBackboneService | None = None,
    ) -> None:
        self.policy_service = policy_service
        self.event_backbone = event_backbone
        self.verifier = EvidenceVerificationEngine()
        self._documents_by_hash: dict[tuple[int, str], IngestedDocumentRecord] = {}
        self._documents_by_id: dict[UUID, IngestedDocumentRecord] = {}
        self._extractions: dict[UUID, DocumentExtractionResult] = {}
        self._emitted_keys: set[str] = set()

    def _enforce_policy(
        self,
        *,
        provider_code: str,
        scope: DataAccessScope,
        classification: DataClassification,
    ) -> bool:
        is_personal = (
            scope == DataAccessScope.PERSONAL
            or classification == DataClassification.PERSONAL_RESTRICTED
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            provider_code,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=scope,
            target_is_shared_pipeline=not is_personal,
        )
        return is_personal

    async def _emit(
        self,
        *,
        event_type: EventType,
        instrument_id: int,
        provider_code: str,
        scope: DataAccessScope,
        classification: DataClassification,
        idem_key: str,
        payload: dict[str, Any],
    ) -> None:
        if idem_key in self._emitted_keys:
            return
        self._emitted_keys.add(idem_key)
        if self.event_backbone is None:
            return
        is_personal = (
            scope == DataAccessScope.PERSONAL
            or classification == DataClassification.PERSONAL_RESTRICTED
        )
        stream = "ifi:personal:fundamental.events" if is_personal else STREAM_NAMES[event_type]
        env = StandardEventEnvelope(
            event_id=str(uuid4()),
            event_type=event_type.value,
            producer="evidence_intelligence_service",
            provider_code=provider_code,
            event_timestamp=datetime.now(timezone.utc),
            idempotency_key=idem_key,
            access_scope=scope,
            data_classification=classification,
            payload={"instrument_id": instrument_id, **payload},
        )
        await self.event_backbone.publish(stream_name=stream, envelope=env)

    async def ingest_and_extract(
        self,
        *,
        instrument_id: int,
        document_name: str,
        document_format: DocumentFormat,
        raw_bytes: bytes,
        source_url: str,
        source_name: str,
        publication_date: date,
        raw_reference: str,
        provider_code: str = "NSE_BSE_PUBLIC",
        scope: DataAccessScope = DataAccessScope.TEAM,
        classification: DataClassification = DataClassification.PUBLIC,
    ) -> tuple[DocumentExtractionResult, bool]:
        """Ingest document idempotently by content hash and extract structured evidence."""
        self._enforce_policy(provider_code=provider_code, scope=scope, classification=classification)
        content_hash = hashlib.sha256(raw_bytes).hexdigest()

        existing = self._documents_by_hash.get((instrument_id, content_hash))
        if existing is not None:
            return self._extractions[existing.document_id], False

        version = sum(
            1
            for d in self._documents_by_id.values()
            if d.instrument_id == instrument_id and d.document_name == document_name
        ) + 1

        doc = IngestedDocumentRecord(
            instrument_id=instrument_id,
            provider_code=provider_code,
            document_name=document_name,
            document_format=document_format,
            source_url=source_url,
            source_name=source_name,
            publication_date=publication_date,
            content_hash=content_hash,
            version=version,
            raw_reference=raw_reference,
            access_scope=scope,
            data_classification=classification,
        )
        self._documents_by_hash[(instrument_id, content_hash)] = doc
        self._documents_by_id[doc.document_id] = doc

        await self._emit(
            event_type=EventType.FUNDAMENTAL_DOCUMENT_RECEIVED,
            instrument_id=instrument_id,
            provider_code=provider_code,
            scope=scope,
            classification=classification,
            idem_key=f"doc_rx:{instrument_id}:{content_hash}",
            payload={"document_id": str(doc.document_id), "content_hash": content_hash},
        )

        try:
            if document_format == DocumentFormat.HTML:
                pages, tables = extract_html(raw_bytes)
            elif document_format == DocumentFormat.PDF:
                pages, tables = extract_pdf(raw_bytes)
            else:
                pages, tables = extract_plain_text(raw_bytes)

            fields = extract_structured_fields(
                document_id=doc.document_id,
                doc_format=document_format,
                pages=pages,
                tables=tables,
            )
            doc.extraction_status = ExtractionStatus.EXTRACTED
            result = DocumentExtractionResult(document=doc, pages=pages, tables=tables, fields=fields)
            self._extractions[doc.document_id] = result
            await self._emit(
                event_type=EventType.FUNDAMENTAL_DOCUMENT_EXTRACTED,
                instrument_id=instrument_id,
                provider_code=provider_code,
                scope=scope,
                classification=classification,
                idem_key=f"doc_ext:{doc.document_id}",
                payload={"document_id": str(doc.document_id), "field_count": len(fields)},
            )
            return result, True
        except Exception as exc:
            doc.extraction_status = ExtractionStatus.FAILED
            doc.extraction_error = str(exc)
            result = DocumentExtractionResult(document=doc)
            self._extractions[doc.document_id] = result
            await self._emit(
                event_type=EventType.FUNDAMENTAL_EVIDENCE_FAILED,
                instrument_id=instrument_id,
                provider_code=provider_code,
                scope=scope,
                classification=classification,
                idem_key=f"doc_fail:{doc.document_id}",
                payload={"document_id": str(doc.document_id), "error": str(exc)},
            )
            return result, True

    async def reconcile_concept(
        self,
        *,
        instrument_id: int,
        concept: str,
        reporting_period: str | None = None,
        authoritative_value: Decimal | None = None,
        is_restatement: bool = False,
        provider_code: str = "NSE_BSE_PUBLIC",
        scope: DataAccessScope = DataAccessScope.TEAM,
        classification: DataClassification = DataClassification.PUBLIC,
    ) -> EvidenceReconciliationResult:
        self._enforce_policy(provider_code=provider_code, scope=scope, classification=classification)
        all_fields: list[ExtractedEvidenceField] = []
        for ext in self._extractions.values():
            if ext.document.instrument_id == instrument_id:
                all_fields.extend(ext.fields)

        rec = self.verifier.reconcile(
            concept=concept,
            reporting_period=reporting_period,
            extracted_fields=all_fields,
            authoritative_value=authoritative_value,
            is_restatement=is_restatement,
        )
        if rec.status == EvidenceVerificationState.VERIFIED:
            await self._emit(
                event_type=EventType.FUNDAMENTAL_EVIDENCE_VERIFIED,
                instrument_id=instrument_id,
                provider_code=provider_code,
                scope=scope,
                classification=classification,
                idem_key=f"ev_ver:{instrument_id}:{concept}:{reporting_period}",
                payload={"concept": concept, "sources_compared": rec.sources_compared},
            )
        elif rec.status == EvidenceVerificationState.DISPUTED:
            await self._emit(
                event_type=EventType.FUNDAMENTAL_EVIDENCE_DISPUTED,
                instrument_id=instrument_id,
                provider_code=provider_code,
                scope=scope,
                classification=classification,
                idem_key=f"ev_disp:{instrument_id}:{concept}:{reporting_period}",
                payload={"concept": concept, "values": rec.values_by_document},
            )
        return rec

    def summary(self, *, scope: DataAccessScope = DataAccessScope.TEAM) -> dict[str, Any]:
        docs = [
            d
            for d in self._documents_by_id.values()
            if scope == DataAccessScope.PERSONAL or d.data_classification != DataClassification.PERSONAL_RESTRICTED
        ]
        return {
            "total_documents": len(docs),
            "extracted_documents": sum(1 for d in docs if d.extraction_status == ExtractionStatus.EXTRACTED),
            "failed_documents": sum(1 for d in docs if d.extraction_status == ExtractionStatus.FAILED),
        }
