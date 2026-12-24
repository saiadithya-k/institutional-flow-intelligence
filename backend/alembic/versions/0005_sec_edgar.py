"""Create SEC EDGAR company, filing, XBRL, and ownership disclosure tables.

Revision ID: 0005_sec_edgar
Revises: 0004_macro_fred
Create Date: 2026-12-10 15:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_sec_edgar"
down_revision: Union[str, Sequence[str], None] = "0004_macro_fred"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create all 9 SEC EDGAR tables."""
    op.create_table(
        "sec_companies",
        sa.Column("cik", sa.String(length=10), nullable=False),
        sa.Column("company_name", sa.String(length=256), nullable=False),
        sa.Column("sic", sa.String(length=16), nullable=True),
        sa.Column("sic_description", sa.String(length=256), nullable=True),
        sa.Column("fiscal_year_end", sa.String(length=8), nullable=True),
        sa.Column("state_of_incorporation", sa.String(length=32), nullable=True),
        sa.Column("entity_type", sa.String(length=64), nullable=True),
        sa.Column("former_names", sa.JSON(), nullable=False),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("cik"),
    )
    op.create_index(op.f("ix_sec_companies_company_name"), "sec_companies", ["company_name"], unique=False)

    op.create_table(
        "sec_company_tickers",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("cik", sa.String(length=10), nullable=False),
        sa.Column("ticker", sa.String(length=32), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["cik"], ["sec_companies.cik"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cik", "ticker", "exchange", name="uq_sec_company_ticker_exchange"),
    )
    op.create_index(op.f("ix_sec_company_tickers_cik"), "sec_company_tickers", ["cik"], unique=False)
    op.create_index("ix_sec_company_tickers_ticker", "sec_company_tickers", ["ticker"], unique=False)

    op.create_table(
        "sec_filings",
        sa.Column("accession_number", sa.String(length=32), nullable=False),
        sa.Column("cik", sa.String(length=10), nullable=False),
        sa.Column("form_type", sa.String(length=32), nullable=False),
        sa.Column("filing_date", sa.Date(), nullable=False),
        sa.Column("report_date", sa.Date(), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("primary_document", sa.String(length=256), nullable=True),
        sa.Column("primary_doc_description", sa.String(length=512), nullable=True),
        sa.Column("filing_size", sa.BigInteger(), nullable=True),
        sa.Column("file_number", sa.String(length=64), nullable=True),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("is_amendment", sa.Boolean(), nullable=False),
        sa.Column("amends_accession_number", sa.String(length=32), nullable=True),
        sa.Column("filing_url", sa.String(length=512), nullable=False),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.Column("ingestion_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["cik"], ["sec_companies.cik"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("accession_number"),
    )
    op.create_index(op.f("ix_sec_filings_cik"), "sec_filings", ["cik"], unique=False)
    op.create_index("ix_sec_filings_cik_form_date", "sec_filings", ["cik", "form_type", "filing_date"], unique=False)
    op.create_index(op.f("ix_sec_filings_filing_date"), "sec_filings", ["filing_date"], unique=False)
    op.create_index(op.f("ix_sec_filings_form_type"), "sec_filings", ["form_type"], unique=False)
    op.create_index(op.f("ix_sec_filings_report_date"), "sec_filings", ["report_date"], unique=False)

    op.create_table(
        "sec_filing_documents",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("accession_number", sa.String(length=32), nullable=False),
        sa.Column("document_name", sa.String(length=256), nullable=False),
        sa.Column("document_type", sa.String(length=64), nullable=False),
        sa.Column("document_url", sa.String(length=512), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("extraction_status", sa.String(length=32), nullable=False),
        sa.Column("extraction_error", sa.Text(), nullable=True),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["accession_number"], ["sec_filings.accession_number"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("accession_number", "document_name", name="uq_sec_filing_doc_name"),
    )
    op.create_index(op.f("ix_sec_filing_documents_accession_number"), "sec_filing_documents", ["accession_number"], unique=False)

    op.create_table(
        "sec_xbrl_facts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("cik", sa.String(length=10), nullable=False),
        sa.Column("accession_number", sa.String(length=32), nullable=False),
        sa.Column("taxonomy", sa.String(length=64), nullable=False),
        sa.Column("concept", sa.String(length=128), nullable=False),
        sa.Column("label", sa.String(length=256), nullable=True),
        sa.Column("unit", sa.String(length=64), nullable=False),
        sa.Column("period_key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Numeric(precision=28, scale=6), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("filed_date", sa.Date(), nullable=False),
        sa.Column("fiscal_year", sa.Integer(), nullable=True),
        sa.Column("fiscal_period", sa.String(length=16), nullable=True),
        sa.Column("frame", sa.String(length=32), nullable=True),
        sa.Column("is_restated", sa.Boolean(), nullable=False),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.Column("ingestion_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["cik"], ["sec_companies.cik"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "cik",
            "accession_number",
            "taxonomy",
            "concept",
            "unit",
            "period_key",
            name="uq_sec_xbrl_fact_identity",
        ),
    )
    op.create_index(op.f("ix_sec_xbrl_facts_accession_number"), "sec_xbrl_facts", ["accession_number"], unique=False)
    op.create_index(op.f("ix_sec_xbrl_facts_cik"), "sec_xbrl_facts", ["cik"], unique=False)
    op.create_index("ix_sec_xbrl_cik_tax_concept", "sec_xbrl_facts", ["cik", "taxonomy", "concept"], unique=False)

    op.create_table(
        "sec_ownership_disclosures",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("accession_number", sa.String(length=32), nullable=False),
        sa.Column("disclosure_type", sa.String(length=32), nullable=False),
        sa.Column("issuer_cik", sa.String(length=10), nullable=True),
        sa.Column("issuer_name", sa.String(length=256), nullable=True),
        sa.Column("cusip", sa.String(length=16), nullable=True),
        sa.Column("reporting_entity_cik", sa.String(length=10), nullable=True),
        sa.Column("reporting_entity_name", sa.String(length=256), nullable=False),
        sa.Column("security_class", sa.String(length=128), nullable=True),
        sa.Column("aggregate_shares", sa.Numeric(precision=24, scale=4), nullable=True),
        sa.Column("ownership_percentage", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column("event_date", sa.Date(), nullable=True),
        sa.Column("filing_date", sa.Date(), nullable=False),
        sa.Column("report_period", sa.Date(), nullable=True),
        sa.Column("is_amendment", sa.Boolean(), nullable=False),
        sa.Column("amendment_number", sa.String(length=16), nullable=True),
        sa.Column("extraction_status", sa.String(length=32), nullable=False),
        sa.Column("source_url", sa.String(length=512), nullable=False),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["accession_number"], ["sec_filings.accession_number"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "accession_number",
            "disclosure_type",
            "reporting_entity_name",
            name="uq_sec_ownership_accession_entity",
        ),
    )
    op.create_index(op.f("ix_sec_ownership_disclosures_accession_number"), "sec_ownership_disclosures", ["accession_number"], unique=False)
    op.create_index(op.f("ix_sec_ownership_disclosures_cusip"), "sec_ownership_disclosures", ["cusip"], unique=False)
    op.create_index(op.f("ix_sec_ownership_disclosures_disclosure_type"), "sec_ownership_disclosures", ["disclosure_type"], unique=False)
    op.create_index(op.f("ix_sec_ownership_disclosures_filing_date"), "sec_ownership_disclosures", ["filing_date"], unique=False)
    op.create_index(op.f("ix_sec_ownership_disclosures_issuer_cik"), "sec_ownership_disclosures", ["issuer_cik"], unique=False)

    op.create_table(
        "sec_13f_holdings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("accession_number", sa.String(length=32), nullable=False),
        sa.Column("manager_cik", sa.String(length=10), nullable=False),
        sa.Column("manager_name", sa.String(length=256), nullable=False),
        sa.Column("report_period", sa.Date(), nullable=False),
        sa.Column("filing_date", sa.Date(), nullable=False),
        sa.Column("issuer_name", sa.String(length=256), nullable=False),
        sa.Column("title_of_class", sa.String(length=128), nullable=False),
        sa.Column("cusip", sa.String(length=16), nullable=False),
        sa.Column("figi", sa.String(length=16), nullable=True),
        sa.Column("value_reported", sa.Numeric(precision=24, scale=4), nullable=False),
        sa.Column("value_units", sa.String(length=32), nullable=False),
        sa.Column("shares_or_principal", sa.Numeric(precision=24, scale=4), nullable=False),
        sa.Column("amount_type", sa.String(length=16), nullable=False),
        sa.Column("put_call", sa.String(length=16), nullable=True),
        sa.Column("investment_discretion", sa.String(length=32), nullable=True),
        sa.Column("other_manager", sa.String(length=64), nullable=True),
        sa.Column("voting_sole", sa.Numeric(precision=24, scale=4), nullable=True),
        sa.Column("voting_shared", sa.Numeric(precision=24, scale=4), nullable=True),
        sa.Column("voting_none", sa.Numeric(precision=24, scale=4), nullable=True),
        sa.Column("is_amendment", sa.Boolean(), nullable=False),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["accession_number"], ["sec_filings.accession_number"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_sec_13f_holdings_accession_number"), "sec_13f_holdings", ["accession_number"], unique=False)
    op.create_index(op.f("ix_sec_13f_holdings_cusip"), "sec_13f_holdings", ["cusip"], unique=False)
    op.create_index("ix_sec_13f_cusip_period", "sec_13f_holdings", ["cusip", "report_period"], unique=False)
    op.create_index(op.f("ix_sec_13f_holdings_manager_cik"), "sec_13f_holdings", ["manager_cik"], unique=False)
    op.create_index("ix_sec_13f_manager_period", "sec_13f_holdings", ["manager_cik", "report_period"], unique=False)
    op.create_index(op.f("ix_sec_13f_holdings_report_period"), "sec_13f_holdings", ["report_period"], unique=False)

    op.create_table(
        "sec_insider_transactions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("accession_number", sa.String(length=32), nullable=False),
        sa.Column("issuer_cik", sa.String(length=10), nullable=False),
        sa.Column("issuer_name", sa.String(length=256), nullable=True),
        sa.Column("reporting_owner_cik", sa.String(length=10), nullable=True),
        sa.Column("reporting_owner_name", sa.String(length=256), nullable=False),
        sa.Column("relationship", sa.JSON(), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=True),
        sa.Column("transaction_code", sa.String(length=16), nullable=False),
        sa.Column("security_title", sa.String(length=256), nullable=False),
        sa.Column("shares", sa.Numeric(precision=24, scale=4), nullable=True),
        sa.Column("price_per_share", sa.Numeric(precision=24, scale=6), nullable=True),
        sa.Column("shares_owned_after", sa.Numeric(precision=24, scale=4), nullable=True),
        sa.Column("direct_or_indirect", sa.String(length=8), nullable=False),
        sa.Column("is_derivative", sa.Boolean(), nullable=False),
        sa.Column("filing_date", sa.Date(), nullable=False),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["accession_number"], ["sec_filings.accession_number"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_sec_insider_transactions_accession_number"), "sec_insider_transactions", ["accession_number"], unique=False)
    op.create_index(op.f("ix_sec_insider_transactions_issuer_cik"), "sec_insider_transactions", ["issuer_cik"], unique=False)
    op.create_index("ix_sec_form4_issuer_date", "sec_insider_transactions", ["issuer_cik", "transaction_date"], unique=False)
    op.create_index(op.f("ix_sec_insider_transactions_transaction_code"), "sec_insider_transactions", ["transaction_code"], unique=False)
    op.create_index(op.f("ix_sec_insider_transactions_transaction_date"), "sec_insider_transactions", ["transaction_date"], unique=False)

    op.create_table(
        "sec_filing_ingestion_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("sync_type", sa.String(length=32), nullable=False),
        sa.Column("cik", sa.String(length=10), nullable=True),
        sa.Column("form_types", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("records_received", sa.Integer(), nullable=False),
        sa.Column("records_inserted", sa.Integer(), nullable=False),
        sa.Column("records_updated", sa.Integer(), nullable=False),
        sa.Column("records_rejected", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_sec_filing_ingestion_runs_cik"), "sec_filing_ingestion_runs", ["cik"], unique=False)
    op.create_index(op.f("ix_sec_filing_ingestion_runs_provider_code"), "sec_filing_ingestion_runs", ["provider_code"], unique=False)
    op.create_index(op.f("ix_sec_filing_ingestion_runs_status"), "sec_filing_ingestion_runs", ["status"], unique=False)
    op.create_index(op.f("ix_sec_filing_ingestion_runs_sync_type"), "sec_filing_ingestion_runs", ["sync_type"], unique=False)


def downgrade() -> None:
    """Drop all 9 SEC EDGAR tables."""
    op.drop_table("sec_filing_ingestion_runs")
    op.drop_table("sec_insider_transactions")
    op.drop_table("sec_13f_holdings")
    op.drop_table("sec_ownership_disclosures")
    op.drop_table("sec_xbrl_facts")
    op.drop_table("sec_filing_documents")
    op.drop_table("sec_filings")
    op.drop_table("sec_company_tickers")
    op.drop_table("sec_companies")

