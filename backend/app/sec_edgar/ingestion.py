"""SEC EDGAR company, filing, XBRL, and ownership ingestion service."""

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.audit import AuditLogger, AuditRecord, StructuredAuditLogger
from app.agent_framework.config import BackoffConfig
from app.agent_framework.events import AgentEvent, EventType
from app.agent_framework.reliability import ExponentialBackoffPolicy
from app.agent_framework.types import AgentRole
from app.core.config import Settings
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import (
    DataAccessPolicyService,
    enforce_derived_output_access,
    enforce_shared_pipeline_access,
)
from app.entitlements.schemas import DerivedOutputLineage
from app.market_data.domain.enums import DiscoveryRunStatus
from app.market_data.providers.sec_edgar.constants import (
    SEC_EDGAR_PROVIDER_CODE,
    SUPPORTED_OWNERSHIP_FORMS,
)
from app.market_data.providers.sec_edgar.filing_parser import (
    parse_13f_information_table_xml,
    parse_form4_xml,
    parse_schedule_13dg_text,
)
from app.market_data.providers.sec_edgar.provider import SecEdgarProvider
from app.market_data.providers.sec_edgar.schemas import (
    SecSubmissionCompany,
    SecSubmissionTicker,
)
from app.market_data.providers.sec_edgar.validators import normalize_cik
from app.sec_edgar.models import SecCompany, SecFiling, SecFilingIngestionRun
from app.sec_edgar.repository import SecRepository

logger = logging.getLogger(__name__)


class SecEventPublisher:
    """Publishes versioned SEC AgentEvent envelopes to Redis Streams with bounded retry."""

    def __init__(
        self,
        redis_client: Redis | None,
        *,
        max_retries: int = 3,
        audit_logger: AuditLogger | None = None,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.redis = redis_client
        self.audit_logger = audit_logger or StructuredAuditLogger()
        self.policy_service = policy_service
        self.backoff = ExponentialBackoffPolicy(
            BackoffConfig(
                initial_delay_seconds=0.1,
                max_delay_seconds=2.0,
                multiplier=2.0,
                max_retries=max_retries,
            )
        )
        self.published_count = 0
        self.failed_count = 0
        self.last_error: str | None = None

    async def publish(
        self,
        *,
        event_type: EventType,
        correlation_id: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> str | None:
        enforce_shared_pipeline_access(
            self.policy_service,
            SEC_EDGAR_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        derived_sources = payload.get("derived_sources")
        if isinstance(derived_sources, list):
            enforce_derived_output_access(
                self.policy_service,
                DerivedOutputLineage(source_providers=derived_sources),
                requested_scope=DataAccessScope.TEAM,
                purpose=DataPurpose.ANALYTICS,
            )
        if self.redis is None:
            self.failed_count += 1
            self.last_error = "Redis client is not configured."
            return None

        event = AgentEvent(
            event_type=event_type,
            schema_version="1.0.0",
            correlation_id=correlation_id,
            source_agent_id=SEC_EDGAR_PROVIDER_CODE,
            idempotency_key=idempotency_key,
            payload=payload,
        )
        fields = event.to_stream_fields()
        attempt = 0
        while True:
            attempt += 1
            try:
                entry_id = await self.redis.xadd(
                    event.stream_name, fields, maxlen=10_000, approximate=True
                )
                self.published_count += 1
                return str(entry_id)
            except Exception as exc:
                self.last_error = str(exc)
                if self.backoff.can_retry(attempt):
                    await asyncio.sleep(self.backoff.compute_delay(attempt))
                    continue
                self.failed_count += 1
                await self.audit_logger.record(
                    AuditRecord(
                        agent_id=SEC_EDGAR_PROVIDER_CODE,
                        agent_role=AgentRole.MARKET_DATA,
                        action="sec.redis.publish.failed",
                        outcome="dropped",
                        correlation_id=correlation_id,
                        metadata={"event_type": event_type.value, "error": str(exc)},
                    )
                )
                return None


class SecIngestionService:
    """Orchestrates idempotent SEC company, filing, XBRL, and ownership ingestion."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        provider: SecEdgarProvider,
        settings: Settings,
        event_publisher: SecEventPublisher | None = None,
        audit_logger: AuditLogger | None = None,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.session = session
        self.provider = provider
        self.settings = settings
        self.repo = SecRepository(session)
        self.event_publisher = event_publisher
        self.audit_logger = audit_logger or StructuredAuditLogger()
        self.policy_service = policy_service

    async def sync_companies_from_tickers(self, *, limit: int = 500) -> SecFilingIngestionRun:
        """Synchronize company CIK-to-ticker mappings from SEC company_tickers.json."""
        enforce_shared_pipeline_access(
            self.policy_service,
            SEC_EDGAR_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        correlation_id = str(uuid4())
        run = SecFilingIngestionRun(
            provider_code=SEC_EDGAR_PROVIDER_CODE,
            sync_type="COMPANIES",
            status=DiscoveryRunStatus.RUNNING.value,
            started_at=datetime.now(timezone.utc),
            metadata_json={"limit": limit},
        )
        self.session.add(run)
        await self.session.flush()

        errors: list[str] = []
        try:
            entries = await self.provider.fetch_company_tickers_catalogue()
            for entry in entries[:limit]:
                run.records_received += 1
                try:
                    cik = normalize_cik(entry["cik_str"])
                    ticker = str(entry["ticker"]).strip().upper()
                    title = str(entry["title"]).strip()
                    comp = SecSubmissionCompany(
                        cik=cik,
                        company_name=title,
                        tickers=[SecSubmissionTicker(ticker=ticker)],
                    )
                    async with self.session.begin_nested():
                        await self.repo.upsert_company(comp)
                    run.records_inserted += 1
                    if self.event_publisher:
                        await self.event_publisher.publish(
                            event_type=EventType.SEC_COMPANY_DISCOVERED,
                            correlation_id=correlation_id,
                            idempotency_key=f"sec:company:{cik}:{ticker}",
                            payload={"provider_code": SEC_EDGAR_PROVIDER_CODE, "cik": cik, "ticker": ticker},
                        )
                except Exception as exc:
                    run.records_rejected += 1
                    errors.append(str(exc))
            await self.session.commit()
            run.status = (
                DiscoveryRunStatus.PARTIAL_FAILURE.value
                if errors and run.records_inserted > 0
                else (DiscoveryRunStatus.FAILED.value if errors else DiscoveryRunStatus.COMPLETED.value)
            )
        except Exception as exc:
            errors.append(str(exc))
            run.status = DiscoveryRunStatus.FAILED.value
            await self.session.rollback()

        run.completed_at = datetime.now(timezone.utc)
        if errors:
            run.error_summary = "; ".join(errors[:20])
        self.session.add(run)
        await self.session.commit()
        await self.session.refresh(run)
        return run

    async def sync_filings(
        self,
        *,
        ciks: list[str],
        form_types: list[str] | None = None,
        include_historical_files: bool = False,
        sync_xbrl: bool = True,
        xbrl_concepts: set[str] | None = None,
    ) -> SecFilingIngestionRun:
        """Synchronize submissions, filings, and optional XBRL facts for target CIKs."""
        enforce_shared_pipeline_access(
            self.policy_service,
            SEC_EDGAR_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        norm_ciks = [normalize_cik(c) for c in ciks]
        allowed_forms = {f.strip().upper() for f in (form_types or []) if f.strip()}
        correlation_id = str(uuid4())

        run = SecFilingIngestionRun(
            provider_code=SEC_EDGAR_PROVIDER_CODE,
            sync_type="FILINGS",
            cik=norm_ciks[0] if len(norm_ciks) == 1 else None,
            form_types=sorted(allowed_forms),
            status=DiscoveryRunStatus.RUNNING.value,
            started_at=datetime.now(timezone.utc),
            metadata_json={"ciks": norm_ciks, "sync_xbrl": sync_xbrl},
        )
        self.session.add(run)
        await self.session.flush()

        errors: list[str] = []
        for cik in norm_ciks:
            try:
                company, filings = await self.provider.fetch_company_submissions(
                    cik, include_historical_files=include_historical_files
                )
                await self.repo.upsert_company(company)

                for filing in filings:
                    if allowed_forms and filing.form_type.upper() not in allowed_forms:
                        continue
                    run.records_received += 1
                    try:
                        async with self.session.begin_nested():
                            outcome = await self.repo.upsert_filing(filing)
                        if outcome == "inserted":
                            run.records_inserted += 1
                            if self.event_publisher:
                                await self.event_publisher.publish(
                                    event_type=EventType.SEC_FILING_DISCOVERED,
                                    correlation_id=correlation_id,
                                    idempotency_key=f"sec:filing:{filing.accession_number}",
                                    payload={
                                        "provider_code": SEC_EDGAR_PROVIDER_CODE,
                                        "cik": cik,
                                        "accession_number": filing.accession_number,
                                        "form_type": filing.form_type,
                                        "filing_date": filing.filing_date.isoformat(),
                                        "report_date": filing.report_date.isoformat() if filing.report_date else None,
                                        "source_url": filing.filing_url,
                                    },
                                )
                        elif outcome == "updated":
                            run.records_updated += 1
                    except Exception as f_exc:
                        run.records_rejected += 1
                        errors.append(f"{filing.accession_number}: {f_exc}")

                if sync_xbrl:
                    facts = await self.provider.fetch_company_facts(cik, concepts=xbrl_concepts)
                    for fact in facts:
                        run.records_received += 1
                        async with self.session.begin_nested():
                            f_out = await self.repo.upsert_xbrl_fact(fact)
                        if f_out == "inserted":
                            run.records_inserted += 1
                await self.session.commit()
            except Exception as exc:
                errors.append(f"CIK {cik}: {exc}")
                await self.session.rollback()

        run.status = (
            DiscoveryRunStatus.PARTIAL_FAILURE.value
            if errors and (run.records_inserted + run.records_updated) > 0
            else (DiscoveryRunStatus.FAILED.value if errors else DiscoveryRunStatus.COMPLETED.value)
        )
        run.completed_at = datetime.now(timezone.utc)
        if errors:
            run.error_summary = "; ".join(errors[:20])
        self.session.add(run)
        await self.session.commit()
        await self.session.refresh(run)

        if self.event_publisher:
            await self.event_publisher.publish(
                event_type=(
                    EventType.SEC_SYNC_FAILED
                    if run.status == DiscoveryRunStatus.FAILED.value
                    else EventType.SEC_SYNC_COMPLETED
                ),
                correlation_id=correlation_id,
                payload={"run_id": run.id, "status": run.status, "inserted": run.records_inserted},
            )
        return run

    async def sync_ownership_for_cik(
        self,
        *,
        cik: str,
        form_types: list[str] | None = None,
        max_filings: int = 10,
    ) -> SecFilingIngestionRun:
        """Download and extract 13F, 13D/13G, and Form 4 documents for stored filings."""
        enforce_shared_pipeline_access(
            self.policy_service,
            SEC_EDGAR_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        norm_cik = normalize_cik(cik)
        target_forms = {
            f.strip().upper()
            for f in (form_types or list(SUPPORTED_OWNERSHIP_FORMS))
        }
        correlation_id = str(uuid4())
        run = SecFilingIngestionRun(
            provider_code=SEC_EDGAR_PROVIDER_CODE,
            sync_type="OWNERSHIP",
            cik=norm_cik,
            form_types=sorted(target_forms),
            status=DiscoveryRunStatus.RUNNING.value,
            started_at=datetime.now(timezone.utc),
        )
        self.session.add(run)
        await self.session.flush()

        stmt = (
            select(SecFiling)
            .where(
                SecFiling.cik == norm_cik,
                SecFiling.form_type.in_(sorted(target_forms)),
            )
            .limit(max_filings)
        )
        filings = list((await self.session.execute(stmt)).scalars().all())
        company = await self.session.get(SecCompany, norm_cik)
        company_name = company.company_name if company else f"CIK {norm_cik}"

        errors: list[str] = []
        for filing in filings:
            run.records_received += 1
            if not filing.primary_document:
                run.records_rejected += 1
                await self.repo.record_document(
                    accession_number=filing.accession_number,
                    document_name="missing",
                    document_type=filing.form_type,
                    document_url=filing.filing_url,
                    extraction_status="INCOMPLETE",
                    extraction_error="Missing primary_document.",
                )
                continue

            try:
                doc_text = await self.provider.fetch_filing_document(filing.filing_url)
                form_up = filing.form_type.upper()

                if "13F" in form_up:
                    holdings = parse_13f_information_table_xml(doc_text)
                    inserted = await self.repo.save_13f_holdings(
                        filing=filing, manager_name=company_name, holdings=holdings
                    )
                    run.records_inserted += inserted
                    await self.repo.record_document(
                        accession_number=filing.accession_number,
                        document_name=filing.primary_document,
                        document_type=filing.form_type,
                        document_url=filing.filing_url,
                        extraction_status="PARSED",
                    )
                    if self.event_publisher and inserted > 0:
                        await self.event_publisher.publish(
                            event_type=EventType.SEC_13F_HOLDING_RECEIVED,
                            correlation_id=correlation_id,
                            idempotency_key=f"sec:13f:{filing.accession_number}",
                            payload={
                                "provider_code": SEC_EDGAR_PROVIDER_CODE,
                                "cik": norm_cik,
                                "accession_number": filing.accession_number,
                                "holdings_count": inserted,
                            },
                        )

                elif form_up in ("4", "4/A"):
                    txs = parse_form4_xml(doc_text)
                    inserted = await self.repo.save_form4_transactions(filing=filing, items=txs)
                    run.records_inserted += inserted
                    await self.repo.record_document(
                        accession_number=filing.accession_number,
                        document_name=filing.primary_document,
                        document_type=filing.form_type,
                        document_url=filing.filing_url,
                        extraction_status="PARSED",
                    )
                    if self.event_publisher and inserted > 0:
                        await self.event_publisher.publish(
                            event_type=EventType.SEC_INSIDER_TRANSACTION_RECEIVED,
                            correlation_id=correlation_id,
                            idempotency_key=f"sec:form4:{filing.accession_number}",
                            payload={
                                "provider_code": SEC_EDGAR_PROVIDER_CODE,
                                "cik": norm_cik,
                                "accession_number": filing.accession_number,
                                "transactions_count": inserted,
                            },
                        )

                elif "13D" in form_up or "13G" in form_up:
                    disc = parse_schedule_13dg_text(
                        doc_text, form_type=filing.form_type, fallback_entity=company_name
                    )
                    created = await self.repo.save_13dg_disclosure(filing=filing, item=disc)
                    if created:
                        run.records_inserted += 1
                    await self.repo.record_document(
                        accession_number=filing.accession_number,
                        document_name=filing.primary_document,
                        document_type=filing.form_type,
                        document_url=filing.filing_url,
                        extraction_status=disc.extraction_status,
                    )
                    if self.event_publisher and created:
                        await self.event_publisher.publish(
                            event_type=EventType.SEC_OWNERSHIP_DISCLOSED,
                            correlation_id=correlation_id,
                            idempotency_key=f"sec:13dg:{filing.accession_number}",
                            payload={
                                "provider_code": SEC_EDGAR_PROVIDER_CODE,
                                "cik": norm_cik,
                                "accession_number": filing.accession_number,
                                "extraction_status": disc.extraction_status,
                            },
                        )
                await self.session.commit()
            except Exception as exc:
                run.records_rejected += 1
                errors.append(f"{filing.accession_number}: {exc}")
                await self.repo.record_document(
                    accession_number=filing.accession_number,
                    document_name=filing.primary_document,
                    document_type=filing.form_type,
                    document_url=filing.filing_url,
                    extraction_status="FAILED",
                    extraction_error=str(exc),
                )
                await self.session.commit()

        run.status = (
            DiscoveryRunStatus.PARTIAL_FAILURE.value
            if errors and run.records_inserted > 0
            else (DiscoveryRunStatus.FAILED.value if errors else DiscoveryRunStatus.COMPLETED.value)
        )
        run.completed_at = datetime.now(timezone.utc)
        if errors:
            run.error_summary = "; ".join(errors[:20])
        self.session.add(run)
        await self.session.commit()
        await self.session.refresh(run)
        return run

