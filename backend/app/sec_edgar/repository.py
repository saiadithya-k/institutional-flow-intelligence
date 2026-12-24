"""Async SQLAlchemy repository for SEC EDGAR companies, filings, XBRL, and ownership."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.market_data.providers.sec_edgar.schemas import (
    Sec13DGDisclosureItem,
    Sec13FHoldingItem,
    SecForm4TransactionItem,
    SecSubmissionCompany,
    SecSubmissionFiling,
    SecXbrlFactItem,
)
from app.sec_edgar.models import (
    Sec13FHolding,
    SecCompany,
    SecCompanyTicker,
    SecFiling,
    SecFilingDocument,
    SecFilingIngestionRun,
    SecInsiderTransaction,
    SecOwnershipDisclosure,
    SecXbrlFact,
)


class SecRepository:
    """Data-access layer for SEC EDGAR persistence."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_company(self, comp: SecSubmissionCompany) -> SecCompany:
        now = datetime.now(timezone.utc)
        existing = await self.session.get(SecCompany, comp.cik)
        if existing is None:
            row = SecCompany(
                cik=comp.cik,
                company_name=comp.company_name,
                sic=comp.sic,
                sic_description=comp.sic_description,
                fiscal_year_end=comp.fiscal_year_end,
                state_of_incorporation=comp.state_of_incorporation,
                entity_type=comp.entity_type,
                former_names=comp.former_names,
                source_metadata=comp.raw_metadata,
                first_seen_at=now,
                last_seen_at=now,
            )
            self.session.add(row)
            await self.session.flush()
        else:
            existing.company_name = comp.company_name
            if comp.sic:
                existing.sic = comp.sic
            if comp.sic_description:
                existing.sic_description = comp.sic_description
            if comp.fiscal_year_end:
                existing.fiscal_year_end = comp.fiscal_year_end
            if comp.former_names:
                existing.former_names = comp.former_names
            existing.last_seen_at = now
            row = existing
            await self.session.flush()

        for tk in comp.tickers:
            stmt = select(SecCompanyTicker).where(
                SecCompanyTicker.cik == comp.cik,
                SecCompanyTicker.ticker == tk.ticker,
                SecCompanyTicker.exchange == tk.exchange,
            )
            t_row = (await self.session.execute(stmt)).scalar_one_or_none()
            if t_row is None:
                self.session.add(
                    SecCompanyTicker(
                        cik=comp.cik,
                        ticker=tk.ticker,
                        exchange=tk.exchange,
                        is_active=True,
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                )
            else:
                t_row.last_seen_at = now
        await self.session.flush()
        return row

    async def upsert_filing(self, filing: SecSubmissionFiling) -> str:
        """Upsert filing by accession_number; returns 'inserted', 'updated', or 'unchanged'."""
        now = datetime.now(timezone.utc)
        existing = await self.session.get(SecFiling, filing.accession_number)
        if existing is None:
            self.session.add(
                SecFiling(
                    accession_number=filing.accession_number,
                    cik=filing.cik,
                    form_type=filing.form_type,
                    filing_date=filing.filing_date,
                    report_date=filing.report_date,
                    accepted_at=filing.accepted_at,
                    primary_document=filing.primary_document,
                    primary_doc_description=filing.primary_doc_description,
                    filing_size=filing.filing_size,
                    file_number=filing.file_number,
                    items=filing.items,
                    is_amendment=filing.is_amendment,
                    filing_url=filing.filing_url,
                    ingestion_timestamp=now,
                )
            )
            await self.session.flush()
            return "inserted"

        if (
            existing.primary_document != filing.primary_document
            or existing.report_date != filing.report_date
        ):
            existing.primary_document = filing.primary_document or existing.primary_document
            existing.report_date = filing.report_date or existing.report_date
            existing.ingestion_timestamp = now
            await self.session.flush()
            return "updated"

        return "unchanged"

    async def upsert_xbrl_fact(self, fact: SecXbrlFactItem) -> str:
        """Insert XBRL fact preserving accession provenance; detect restatements across accessions."""
        now = datetime.now(timezone.utc)
        stmt = select(SecXbrlFact).where(
            SecXbrlFact.cik == fact.cik,
            SecXbrlFact.accession_number == fact.accession_number,
            SecXbrlFact.taxonomy == fact.taxonomy,
            SecXbrlFact.concept == fact.concept,
            SecXbrlFact.unit == fact.unit,
            SecXbrlFact.period_key == fact.period_key,
        )
        existing = (await self.session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            return "unchanged"

        # Check if an earlier accession reported a different value for the same period & unit
        prior_stmt = select(SecXbrlFact).where(
            SecXbrlFact.cik == fact.cik,
            SecXbrlFact.taxonomy == fact.taxonomy,
            SecXbrlFact.concept == fact.concept,
            SecXbrlFact.unit == fact.unit,
            SecXbrlFact.period_key == fact.period_key,
            SecXbrlFact.accession_number != fact.accession_number,
        )
        prior_fact = (await self.session.execute(prior_stmt)).scalars().first()
        is_restated = prior_fact is not None and prior_fact.value != fact.value

        self.session.add(
            SecXbrlFact(
                cik=fact.cik,
                accession_number=fact.accession_number,
                taxonomy=fact.taxonomy,
                concept=fact.concept,
                label=fact.label,
                unit=fact.unit,
                period_key=fact.period_key,
                value=fact.value,
                start_date=fact.start_date,
                end_date=fact.end_date,
                filed_date=fact.filed_date,
                fiscal_year=fact.fiscal_year,
                fiscal_period=fact.fiscal_period,
                frame=fact.frame,
                is_restated=is_restated,
                source_metadata=fact.raw_metadata,
                ingestion_timestamp=now,
            )
        )
        await self.session.flush()
        return "inserted"

    async def record_document(
        self,
        *,
        accession_number: str,
        document_name: str,
        document_type: str,
        document_url: str,
        extraction_status: str,
        extraction_error: str | None = None,
    ) -> SecFilingDocument:
        now = datetime.now(timezone.utc)
        stmt = select(SecFilingDocument).where(
            SecFilingDocument.accession_number == accession_number,
            SecFilingDocument.document_name == document_name,
        )
        doc = (await self.session.execute(stmt)).scalar_one_or_none()
        if doc is None:
            doc = SecFilingDocument(
                accession_number=accession_number,
                document_name=document_name,
                document_type=document_type,
                document_url=document_url,
                extraction_status=extraction_status,
                extraction_error=extraction_error,
                downloaded_at=now,
            )
            self.session.add(doc)
        else:
            doc.extraction_status = extraction_status
            doc.extraction_error = extraction_error
            doc.downloaded_at = now
        await self.session.flush()
        return doc

    async def save_13f_holdings(
        self,
        *,
        filing: SecFiling,
        manager_name: str,
        holdings: list[Sec13FHoldingItem],
    ) -> int:
        existing_count = (
            await self.session.execute(
                select(func.count())
                .select_from(Sec13FHolding)
                .where(Sec13FHolding.accession_number == filing.accession_number)
            )
        ).scalar_one()
        if existing_count > 0:
            return 0

        now = datetime.now(timezone.utc)
        rep_period = filing.report_date or filing.filing_date
        for h in holdings:
            self.session.add(
                Sec13FHolding(
                    accession_number=filing.accession_number,
                    manager_cik=filing.cik,
                    manager_name=manager_name,
                    report_period=rep_period,
                    filing_date=filing.filing_date,
                    issuer_name=h.issuer_name,
                    title_of_class=h.title_of_class,
                    cusip=h.cusip,
                    figi=h.figi,
                    value_reported=h.value_reported,
                    value_units=h.value_units,
                    shares_or_principal=h.shares_or_principal,
                    amount_type=h.amount_type,
                    put_call=h.put_call,
                    investment_discretion=h.investment_discretion,
                    other_manager=h.other_manager,
                    voting_sole=h.voting_sole,
                    voting_shared=h.voting_shared,
                    voting_none=h.voting_none,
                    is_amendment=filing.is_amendment,
                    extracted_at=now,
                )
            )
        await self.session.flush()
        return len(holdings)

    async def save_13dg_disclosure(
        self, *, filing: SecFiling, item: Sec13DGDisclosureItem
    ) -> bool:
        stmt = select(SecOwnershipDisclosure).where(
            SecOwnershipDisclosure.accession_number == filing.accession_number,
            SecOwnershipDisclosure.disclosure_type == item.disclosure_type,
            SecOwnershipDisclosure.reporting_entity_name == item.reporting_entity_name,
        )
        if (await self.session.execute(stmt)).scalar_one_or_none() is not None:
            return False

        self.session.add(
            SecOwnershipDisclosure(
                accession_number=filing.accession_number,
                disclosure_type=item.disclosure_type,
                issuer_cik=item.issuer_cik,
                issuer_name=item.issuer_name,
                cusip=item.cusip,
                reporting_entity_cik=item.reporting_entity_cik or filing.cik,
                reporting_entity_name=item.reporting_entity_name,
                security_class=item.security_class,
                aggregate_shares=item.aggregate_shares,
                ownership_percentage=item.ownership_percentage,
                event_date=item.event_date,
                filing_date=filing.filing_date,
                report_period=filing.report_date,
                is_amendment=filing.is_amendment,
                amendment_number=item.amendment_number,
                extraction_status=item.extraction_status,
                source_url=filing.filing_url,
            )
        )
        await self.session.flush()
        return True

    async def save_form4_transactions(
        self, *, filing: SecFiling, items: list[SecForm4TransactionItem]
    ) -> int:
        existing_count = (
            await self.session.execute(
                select(func.count())
                .select_from(SecInsiderTransaction)
                .where(SecInsiderTransaction.accession_number == filing.accession_number)
            )
        ).scalar_one()
        if existing_count > 0:
            return 0

        now = datetime.now(timezone.utc)
        for t in items:
            self.session.add(
                SecInsiderTransaction(
                    accession_number=filing.accession_number,
                    issuer_cik=t.issuer_cik,
                    issuer_name=t.issuer_name,
                    reporting_owner_cik=t.reporting_owner_cik,
                    reporting_owner_name=t.reporting_owner_name,
                    relationship=t.relationship,
                    transaction_date=t.transaction_date,
                    transaction_code=t.transaction_code,
                    security_title=t.security_title,
                    shares=t.shares,
                    price_per_share=t.price_per_share,
                    shares_owned_after=t.shares_owned_after,
                    direct_or_indirect=t.direct_or_indirect,
                    is_derivative=t.is_derivative,
                    filing_date=filing.filing_date,
                    extracted_at=now,
                )
            )
        await self.session.flush()
        return len(items)

