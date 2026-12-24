"""Evidence verification, conflict detection, and restatement reconciliation."""

from decimal import Decimal

from app.fundamental.evidence.enums import EvidenceVerificationState
from app.fundamental.evidence.schemas import (
    EvidenceAuditEntry,
    EvidenceReconciliationResult,
    ExtractedEvidenceField,
)


class EvidenceVerificationEngine:
    """Reconciles extracted evidence across multiple sources without overwriting verified facts."""

    def reconcile(
        self,
        *,
        concept: str,
        reporting_period: str | None,
        extracted_fields: list[ExtractedEvidenceField],
        authoritative_value: Decimal | None = None,
        is_restatement: bool = False,
        actor: str = "evidence_verifier",
    ) -> EvidenceReconciliationResult:
        matching = [
            f
            for f in extracted_fields
            if f.concept == concept and (reporting_period is None or f.reporting_period == reporting_period)
        ]
        by_doc = {str(f.document_id): f.extracted_value for f in matching}
        distinct_vals = {f.extracted_value for f in matching}

        if not matching:
            return EvidenceReconciliationResult(
                concept=concept,
                reporting_period=reporting_period,
                status=EvidenceVerificationState.UNVERIFIED,
                sources_compared=0,
                resolution_note="No extracted evidence fields available for reconciliation.",
                audit_trail=[
                    EvidenceAuditEntry(
                        action="RECONCILE_EMPTY",
                        actor=actor,
                        previous_state=None,
                        new_state=EvidenceVerificationState.UNVERIFIED,
                        note="Zero sources available.",
                    )
                ],
            )

        if is_restatement:
            return EvidenceReconciliationResult(
                concept=concept,
                reporting_period=reporting_period,
                status=EvidenceVerificationState.SUPERSEDED,
                sources_compared=len(matching),
                values_by_document=by_doc,
                conflicting_values=len(distinct_vals) > 1,
                is_restatement=True,
                resolution_note="Prior extracted figure marked SUPERSEDED due to documented restatement.",
                audit_trail=[
                    EvidenceAuditEntry(
                        action="MARK_RESTATEMENT",
                        actor=actor,
                        previous_state=EvidenceVerificationState.EXTRACTED,
                        new_state=EvidenceVerificationState.SUPERSEDED,
                        note="Restatement flagged; authoritative financial facts preserved separately.",
                    )
                ],
            )

        # Check conflict across sources or against authoritative verified fact
        conflict_with_auth = (
            authoritative_value is not None
            and any(f.numeric_value is not None and f.numeric_value != authoritative_value for f in matching)
        )
        if len(distinct_vals) > 1 or conflict_with_auth:
            return EvidenceReconciliationResult(
                concept=concept,
                reporting_period=reporting_period,
                status=EvidenceVerificationState.DISPUTED,
                sources_compared=len(matching),
                values_by_document=by_doc,
                conflicting_values=True,
                resolution_note=(
                    "Conflicting figures detected across sources or against authoritative record; "
                    "authoritative fact NOT overwritten."
                ),
                audit_trail=[
                    EvidenceAuditEntry(
                        action="CONFLICT_DETECTED",
                        actor=actor,
                        previous_state=EvidenceVerificationState.EXTRACTED,
                        new_state=EvidenceVerificationState.DISPUTED,
                        note=f"Distinct values={sorted(distinct_vals)}, authoritative={authoritative_value}",
                    )
                ],
            )

        return EvidenceReconciliationResult(
            concept=concept,
            reporting_period=reporting_period,
            status=EvidenceVerificationState.VERIFIED,
            sources_compared=len(matching),
            values_by_document=by_doc,
            conflicting_values=False,
            resolution_note="All compared sources agree.",
            audit_trail=[
                EvidenceAuditEntry(
                    action="EVIDENCE_VERIFIED",
                    actor=actor,
                    previous_state=EvidenceVerificationState.EXTRACTED,
                    new_state=EvidenceVerificationState.VERIFIED,
                    note="Corroborated across sources.",
                )
            ],
        )
