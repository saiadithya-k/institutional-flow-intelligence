"""FundamentalDataService for M3.1 data foundation, provenance, revisions, and events."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import EventType, STREAM_NAMES
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.fundamental.enums import (
    AccountingScope,
    FactRevisionStatus,
    PeriodType,
)
from app.fundamental.models import (
    FundamentalCompany,
    FundamentalFiling,
    FundamentalFilingDocument,
    FundamentalFinancialFact,
    FundamentalFinancialPeriod,
    FundamentalMaterialEvent,
    FundamentalResearchRun,
    FundamentalShareholdingSnapshot,
    FundamentalSource,
)
from app.fundamental.schemas import (
    FundamentalCompanySchema,
    FundamentalFilingDocumentSchema,
    FundamentalFilingSchema,
    FundamentalFinancialFactSchema,
    FundamentalFinancialPeriodSchema,
    FundamentalMaterialEventSchema,
    FundamentalResearchRunSchema,
    FundamentalShareholdingSnapshotSchema,
    FundamentalSourceSchema,
)


class FundamentalDataService:
    """Manages fundamental sources, companies, filings, versioned facts, shareholding, and events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        session: AsyncSession | None = None,
        event_backbone: EventBackboneService | None = None,
    ) -> None:
        self.policy_service = policy_service
        self.session = session
        self.event_backbone = event_backbone
        self._emitted_keys: set[str] = set()

    def _enforce_access(
        self,
        *,
        provider_code: str = "NSE_BSE_PUBLIC",
        purposes: list[DataPurpose] | None = None,
        scope: DataAccessScope = DataAccessScope.TEAM,
        classification: DataClassification = DataClassification.PUBLIC,
    ) -> None:
        is_personal = (
            scope == DataAccessScope.PERSONAL
            or classification == DataClassification.PERSONAL_RESTRICTED
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            provider_code,
            purposes=purposes or [DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=scope,
            target_is_shared_pipeline=not is_personal,
        )

    async def _emit_fundamental_event(
        self,
        *,
        event_type: EventType,
        instrument_id: int,
        idem_key: str,
        payload: dict[str, Any],
        provider_code: str = "NSE_BSE_PUBLIC",
        scope: DataAccessScope = DataAccessScope.TEAM,
        classification: DataClassification = DataClassification.PUBLIC,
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
        stream = (
            "ifi:personal:fundamental.events"
            if is_personal
            else STREAM_NAMES[event_type]
        )
        env = StandardEventEnvelope(
            event_id=str(uuid4()),
            event_type=event_type.value,
            producer="fundamental_data_service",
            provider_code=provider_code,
            event_timestamp=datetime.now(timezone.utc),
            idempotency_key=idem_key,
            access_scope=scope,
            data_classification=classification,
            payload={"instrument_id": instrument_id, **payload},
        )
        await self.event_backbone.publish(stream_name=stream, envelope=env)

    async def register_source(self, src: FundamentalSourceSchema) -> FundamentalSource:
        self._enforce_access(provider_code="NSE_BSE_PUBLIC")
        assert self.session is not None
        existing = await self.session.scalar(
            select(FundamentalSource).where(FundamentalSource.source_code == src.source_code)
        )
        if existing is not None:
            return existing
        row = FundamentalSource(**src.model_dump(exclude={"id"}))
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def upsert_company(self, comp: FundamentalCompanySchema) -> FundamentalCompany:
        self._enforce_access(
            scope=comp.access_scope,
            classification=comp.data_classification,
        )
        assert self.session is not None
        existing = await self.session.scalar(
            select(FundamentalCompany).where(
                FundamentalCompany.instrument_id == comp.instrument_id
            )
        )
        if existing is not None:
            return existing
        row = FundamentalCompany(
            **{
                **comp.model_dump(exclude={"id"}),
                "data_classification": comp.data_classification.value,
                "access_scope": comp.access_scope.value,
            }
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def ingest_filing(
        self,
        filing: FundamentalFilingSchema,
        *,
        provider_code: str = "NSE_BSE_PUBLIC",
    ) -> tuple[FundamentalFiling, bool]:
        """Persist a filing idempotently (returns (row, created))."""
        self._enforce_access(provider_code=provider_code)
        assert self.session is not None
        existing = await self.session.scalar(
            select(FundamentalFiling).where(
                FundamentalFiling.source_id == filing.source_id,
                FundamentalFiling.document_identifier == filing.document_identifier,
            )
        )
        if existing is not None:
            return existing, False
        row = FundamentalFiling(
            **{
                **filing.model_dump(exclude={"id"}),
                "filing_type": filing.filing_type.value,
                "extraction_status": filing.extraction_status.value,
                "verification_status": filing.verification_status.value,
            }
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        await self._emit_fundamental_event(
            event_type=EventType.FUNDAMENTAL_FILING_RECEIVED,
            instrument_id=filing.instrument_id,
            idem_key=f"filing:{filing.source_id}:{filing.document_identifier}",
            payload={"filing_id": row.id, "filing_type": filing.filing_type.value},
            provider_code=provider_code,
        )
        return row, True

    async def add_filing_document(
        self, doc: FundamentalFilingDocumentSchema
    ) -> FundamentalFilingDocument:
        self._enforce_access()
        assert self.session is not None
        existing = await self.session.scalar(
            select(FundamentalFilingDocument).where(
                FundamentalFilingDocument.filing_id == doc.filing_id,
                FundamentalFilingDocument.document_name == doc.document_name,
            )
        )
        if existing is not None:
            return existing
        row = FundamentalFilingDocument(
            **{
                **doc.model_dump(exclude={"id"}),
                "extraction_status": doc.extraction_status.value,
                "verification_status": doc.verification_status.value,
            }
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def get_or_create_period(
        self, period: FundamentalFinancialPeriodSchema
    ) -> FundamentalFinancialPeriod:
        self._enforce_access()
        assert self.session is not None
        existing = await self.session.scalar(
            select(FundamentalFinancialPeriod).where(
                FundamentalFinancialPeriod.company_id == period.company_id,
                FundamentalFinancialPeriod.period_type == period.period_type.value,
                FundamentalFinancialPeriod.financial_year == period.financial_year,
                FundamentalFinancialPeriod.fiscal_quarter == period.fiscal_quarter,
                FundamentalFinancialPeriod.accounting_scope == period.accounting_scope.value,
            )
        )
        if existing is not None:
            return existing
        row = FundamentalFinancialPeriod(
            **{
                **period.model_dump(exclude={"id"}),
                "period_type": period.period_type.value,
                "accounting_scope": period.accounting_scope.value,
            }
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def record_financial_fact(
        self,
        fact: FundamentalFinancialFactSchema,
        *,
        provider_code: str = "NSE_BSE_PUBLIC",
    ) -> FundamentalFinancialFact:
        """Persist a financial fact without overwriting historical revisions."""
        self._enforce_access(provider_code=provider_code)
        assert self.session is not None
        prior_rows = (
            await self.session.scalars(
                select(FundamentalFinancialFact)
                .where(
                    FundamentalFinancialFact.period_id == fact.period_id,
                    FundamentalFinancialFact.concept == fact.concept,
                    FundamentalFinancialFact.accounting_scope == fact.accounting_scope.value,
                )
                .order_by(FundamentalFinancialFact.revision_number.desc())
            )
        ).all()

        rev_num = 1
        rev_status = fact.revision_status
        supersedes_id = fact.supersedes_fact_id
        if prior_rows:
            latest = prior_rows[0]
            if latest.value == fact.value and latest.source_filing_id == fact.source_filing_id:
                return latest
            latest.revision_status = FactRevisionStatus.SUPERSEDED.value
            rev_num = latest.revision_number + 1
            rev_status = FactRevisionStatus.RESTATED
            supersedes_id = latest.id

        row = FundamentalFinancialFact(
            **{
                **fact.model_dump(exclude={"id"}),
                "period_type": fact.period_type.value,
                "accounting_scope": fact.accounting_scope.value,
                "revision_status": rev_status.value,
                "revision_number": rev_num,
                "supersedes_fact_id": supersedes_id,
                "verification_status": fact.verification_status.value,
            }
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        await self._emit_fundamental_event(
            event_type=EventType.FUNDAMENTAL_FINANCIALS_UPDATED,
            instrument_id=fact.instrument_id,
            idem_key=f"fact:{fact.period_id}:{fact.concept}:{fact.accounting_scope.value}:r{rev_num}",
            payload={"fact_id": row.id, "concept": fact.concept, "revision": rev_num},
            provider_code=provider_code,
        )
        return row

    async def record_shareholding(
        self,
        snap: FundamentalShareholdingSnapshotSchema,
        *,
        provider_code: str = "NSE_BSE_PUBLIC",
    ) -> FundamentalShareholdingSnapshot:
        self._enforce_access(provider_code=provider_code)
        assert self.session is not None
        existing = await self.session.scalar(
            select(FundamentalShareholdingSnapshot).where(
                FundamentalShareholdingSnapshot.company_id == snap.company_id,
                FundamentalShareholdingSnapshot.as_of_date == snap.as_of_date,
                FundamentalShareholdingSnapshot.source_filing_id == snap.source_filing_id,
            )
        )
        if existing is not None:
            return existing
        row = FundamentalShareholdingSnapshot(
            **{
                **snap.model_dump(exclude={"id"}),
                "verification_status": snap.verification_status.value,
            }
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        await self._emit_fundamental_event(
            event_type=EventType.FUNDAMENTAL_SHAREHOLDING_UPDATED,
            instrument_id=snap.instrument_id,
            idem_key=f"sh:{snap.company_id}:{snap.as_of_date.isoformat()}:{snap.source_filing_id}",
            payload={"snapshot_id": row.id, "quarter_label": snap.quarter_label},
            provider_code=provider_code,
        )
        return row

    async def record_material_event(
        self,
        ev: FundamentalMaterialEventSchema,
        *,
        provider_code: str = "NSE_BSE_PUBLIC",
    ) -> FundamentalMaterialEvent:
        self._enforce_access(provider_code=provider_code)
        assert self.session is not None
        existing = await self.session.scalar(
            select(FundamentalMaterialEvent).where(
                FundamentalMaterialEvent.company_id == ev.company_id,
                FundamentalMaterialEvent.document_identifier == ev.document_identifier,
            )
        )
        if existing is not None:
            return existing
        row = FundamentalMaterialEvent(
            **{
                **ev.model_dump(exclude={"id"}),
                "verification_status": ev.verification_status.value,
            }
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        await self._emit_fundamental_event(
            event_type=EventType.FUNDAMENTAL_MATERIAL_EVENT_DETECTED,
            instrument_id=ev.instrument_id,
            idem_key=f"mat_ev:{ev.company_id}:{ev.document_identifier}",
            payload={"event_id": row.id, "category": ev.event_category},
            provider_code=provider_code,
        )
        return row

    async def create_research_run(self, run: FundamentalResearchRunSchema) -> FundamentalResearchRun:
        self._enforce_access(
            scope=run.access_scope,
            classification=run.data_classification,
        )
        assert self.session is not None
        row = FundamentalResearchRun(
            **{
                **run.model_dump(exclude={"id"}),
                "state": run.state.value,
                "specialist_roles": [r.value for r in run.specialist_roles],
                "jury_role": run.jury_role.value,
                "data_classification": run.data_classification.value,
                "access_scope": run.access_scope.value,
            }
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def list_companies(self) -> list[FundamentalCompany]:
        self._enforce_access()
        assert self.session is not None
        rows = (
            await self.session.scalars(
                select(FundamentalCompany).where(
                    FundamentalCompany.data_classification == DataClassification.PUBLIC.value
                )
            )
        ).all()
        return list(rows)

    async def get_company(self, instrument_id: int) -> FundamentalCompany | None:
        self._enforce_access()
        assert self.session is not None
        return await self.session.scalar(
            select(FundamentalCompany).where(
                FundamentalCompany.instrument_id == instrument_id,
                FundamentalCompany.data_classification == DataClassification.PUBLIC.value,
            )
        )

    async def list_filings(self, instrument_id: int) -> list[FundamentalFiling]:
        comp = await self.get_company(instrument_id)
        if comp is None:
            return []
        assert self.session is not None
        return list(
            (
                await self.session.scalars(
                    select(FundamentalFiling)
                    .where(FundamentalFiling.instrument_id == instrument_id)
                    .order_by(FundamentalFiling.publication_date.desc())
                )
            ).all()
        )

    async def list_financials(
        self,
        instrument_id: int,
        *,
        period_type: PeriodType | None = None,
        accounting_scope: AccountingScope | None = None,
    ) -> list[FundamentalFinancialFact]:
        comp = await self.get_company(instrument_id)
        if comp is None:
            return []
        assert self.session is not None
        stmt = select(FundamentalFinancialFact).where(
            FundamentalFinancialFact.instrument_id == instrument_id
        )
        if period_type is not None:
            stmt = stmt.where(FundamentalFinancialFact.period_type == period_type.value)
        if accounting_scope is not None:
            stmt = stmt.where(FundamentalFinancialFact.accounting_scope == accounting_scope.value)
        stmt = stmt.order_by(FundamentalFinancialFact.period_end.desc(), FundamentalFinancialFact.revision_number.desc())
        return list((await self.session.scalars(stmt)).all())

    async def list_shareholding(self, instrument_id: int) -> list[FundamentalShareholdingSnapshot]:
        comp = await self.get_company(instrument_id)
        if comp is None:
            return []
        assert self.session is not None
        return list(
            (
                await self.session.scalars(
                    select(FundamentalShareholdingSnapshot)
                    .where(FundamentalShareholdingSnapshot.instrument_id == instrument_id)
                    .order_by(FundamentalShareholdingSnapshot.as_of_date.desc())
                )
            ).all()
        )

    async def list_announcements(self, instrument_id: int) -> list[FundamentalMaterialEvent]:
        comp = await self.get_company(instrument_id)
        if comp is None:
            return []
        assert self.session is not None
        return list(
            (
                await self.session.scalars(
                    select(FundamentalMaterialEvent)
                    .where(FundamentalMaterialEvent.instrument_id == instrument_id)
                    .order_by(FundamentalMaterialEvent.publication_date.desc())
                )
            ).all()
        )

    async def calculate_company_metrics(
        self,
        instrument_id: int,
        *,
        accounting_scope: AccountingScope = AccountingScope.CONSOLIDATED,
        publish_events: bool = True,
    ) -> Any:
        """Compute deterministic M3.2 metrics, trends, anomalies, and data quality from DB facts."""
        from app.fundamental.calculators import (
            FactInput,
            FundamentalAnalysisResult,
            FundamentalCalculationEngine,
        )
        from app.fundamental.enums import VerificationStatus

        comp = await self.get_company(instrument_id)
        if comp is None:
            return None
        assert self.session is not None
        periods_rows = (
            await self.session.scalars(
                select(FundamentalFinancialPeriod).where(
                    FundamentalFinancialPeriod.instrument_id == instrument_id
                )
            )
        ).all()
        quarter_by_period_id = {p.id: p.fiscal_quarter for p in periods_rows}
        fact_rows = (
            await self.session.scalars(
                select(FundamentalFinancialFact).where(
                    FundamentalFinancialFact.instrument_id == instrument_id
                )
            )
        ).all()

        fact_inputs = [
            FactInput(
                fact_id=f.id,
                source_filing_id=f.source_filing_id,
                instrument_id=f.instrument_id,
                concept=f.concept,
                value=f.value,
                unit=f.unit,
                currency=f.currency,
                period_type=PeriodType(f.period_type),
                financial_year=f.financial_year,
                fiscal_quarter=quarter_by_period_id.get(f.period_id, "FY"),
                period_start=f.period_start,
                period_end=f.period_end,
                accounting_scope=AccountingScope(f.accounting_scope),
                revision_status=FactRevisionStatus(f.revision_status),
                revision_number=f.revision_number,
                verification_status=VerificationStatus(f.verification_status),
            )
            for f in fact_rows
        ]
        engine = FundamentalCalculationEngine()
        res: FundamentalAnalysisResult = engine.evaluate(
            instrument_id=instrument_id,
            facts=fact_inputs,
            accounting_scope=accounting_scope,
            expected_currency=comp.currency,
        )
        if publish_events and fact_inputs:
            max_fact_id = max(f.fact_id for f in fact_inputs)
            await self._emit_fundamental_event(
                event_type=EventType.FUNDAMENTAL_METRICS_CALCULATED,
                instrument_id=instrument_id,
                idem_key=f"metrics:{instrument_id}:{accounting_scope.value}:{max_fact_id}",
                payload={
                    "accounting_scope": accounting_scope.value,
                    "annual_count": len(res.annual_metrics),
                    "quarterly_count": len(res.quarterly_metrics),
                    "ttm_count": len(res.ttm_metrics),
                },
            )
            for anom in res.anomalies:
                await self._emit_fundamental_event(
                    event_type=EventType.FUNDAMENTAL_ANOMALY_DETECTED,
                    instrument_id=instrument_id,
                    idem_key=f"anom:{instrument_id}:{anom.rule_id}:{anom.period_label}:{accounting_scope.value}",
                    payload={"rule_id": anom.rule_id, "severity": anom.severity.value},
                )
        return res
