"""Create M3.1 fundamental_* tables linked to instruments.id.

Revision ID: 0022_fundamental_core
Revises: 0021_historical_replay
Create Date: 2026-12-13 17:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022_fundamental_core"
down_revision: str | None = "0021_historical_replay"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fundamental_sources",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_code", sa.String(length=64), nullable=False),
        sa.Column("source_name", sa.String(length=128), nullable=False),
        sa.Column("source_type", sa.String(length=64), nullable=False, server_default="EXCHANGE_DISCLOSURE"),
        sa.Column("base_url", sa.String(length=512), nullable=False),
        sa.Column("is_free_tier", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("availability_status", sa.String(length=32), nullable=False, server_default="AVAILABLE"),
        sa.Column("access_notes", sa.Text(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source_code", name="uq_fundamental_sources_code"),
    )
    op.create_index("ix_fundamental_sources_code", "fundamental_sources", ["source_code"])

    op.create_table(
        "fundamental_companies",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("isin", sa.String(length=12), nullable=True),
        sa.Column("cin", sa.String(length=32), nullable=True),
        sa.Column("nse_symbol", sa.String(length=32), nullable=True),
        sa.Column("bse_scrip_code", sa.String(length=16), nullable=True),
        sa.Column("company_name", sa.String(length=256), nullable=False),
        sa.Column("sector", sa.String(length=128), nullable=True),
        sa.Column("industry", sa.String(length=128), nullable=True),
        sa.Column("currency", sa.String(length=16), nullable=False, server_default="INR"),
        sa.Column("fiscal_year_end_month", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("data_classification", sa.String(length=32), nullable=False, server_default="PUBLIC"),
        sa.Column("access_scope", sa.String(length=24), nullable=False, server_default="TEAM"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("instrument_id", name="uq_fundamental_companies_instrument_id"),
    )
    op.create_index("ix_fundamental_companies_isin", "fundamental_companies", ["isin"])
    op.create_index("ix_fundamental_companies_nse_symbol", "fundamental_companies", ["nse_symbol"])

    op.create_table(
        "fundamental_filings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("fundamental_companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("fundamental_sources.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("filing_type", sa.String(length=48), nullable=False),
        sa.Column("exchange_code", sa.String(length=32), nullable=False),
        sa.Column("document_identifier", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("publication_date", sa.Date(), nullable=False),
        sa.Column("retrieval_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_url", sa.String(length=512), nullable=False),
        sa.Column("source_name", sa.String(length=128), nullable=False),
        sa.Column("document_hash", sa.String(length=128), nullable=True),
        sa.Column("extraction_status", sa.String(length=24), nullable=False, server_default="PENDING"),
        sa.Column("verification_status", sa.String(length=24), nullable=False, server_default="UNVERIFIED"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source_id", "document_identifier", name="uq_fundamental_filing_src_doc"),
    )
    op.create_index("ix_fundamental_filings_inst_pub", "fundamental_filings", ["instrument_id", "publication_date"])

    op.create_table(
        "fundamental_filing_documents",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("filing_id", sa.Integer(), sa.ForeignKey("fundamental_filings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_name", sa.String(length=256), nullable=False),
        sa.Column("document_type", sa.String(length=64), nullable=False),
        sa.Column("source_url", sa.String(length=512), nullable=False),
        sa.Column("document_hash", sa.String(length=128), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("relevant_section", sa.String(length=256), nullable=True),
        sa.Column("extraction_status", sa.String(length=24), nullable=False, server_default="PENDING"),
        sa.Column("verification_status", sa.String(length=24), nullable=False, server_default="UNVERIFIED"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("filing_id", "document_name", name="uq_fundamental_filing_doc_name"),
    )

    op.create_table(
        "fundamental_financial_periods",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("fundamental_companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("period_type", sa.String(length=24), nullable=False),
        sa.Column("financial_year", sa.String(length=16), nullable=False),
        sa.Column("fiscal_quarter", sa.String(length=8), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("accounting_scope", sa.String(length=24), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False, server_default="INR"),
        sa.Column("source_filing_id", sa.Integer(), sa.ForeignKey("fundamental_filings.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("company_id", "period_type", "financial_year", "fiscal_quarter", "accounting_scope", name="uq_fundamental_period_identity"),
    )

    op.create_table(
        "fundamental_financial_facts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("period_id", sa.Integer(), sa.ForeignKey("fundamental_financial_periods.id", ondelete="CASCADE"), nullable=False),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("concept", sa.String(length=128), nullable=False),
        sa.Column("label", sa.String(length=256), nullable=True),
        sa.Column("period_type", sa.String(length=24), nullable=False),
        sa.Column("financial_year", sa.String(length=16), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(28, 6), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False, server_default="INR"),
        sa.Column("unit", sa.String(length=32), nullable=False, server_default="INR_CRORES"),
        sa.Column("accounting_scope", sa.String(length=24), nullable=False),
        sa.Column("source_filing_id", sa.Integer(), sa.ForeignKey("fundamental_filings.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("revision_status", sa.String(length=24), nullable=False, server_default="ORIGINAL"),
        sa.Column("revision_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("supersedes_fact_id", sa.Integer(), sa.ForeignKey("fundamental_financial_facts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("retrieval_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("publication_date", sa.Date(), nullable=False),
        sa.Column("verification_status", sa.String(length=24), nullable=False, server_default="UNVERIFIED"),
        sa.Column("relevant_section", sa.String(length=256), nullable=True),
        sa.Column("source_url", sa.String(length=512), nullable=False),
        sa.Column("source_name", sa.String(length=128), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("period_id", "concept", "accounting_scope", "revision_number", name="uq_fundamental_fact_revision"),
    )
    op.create_index("ix_fundamental_facts_inst_concept", "fundamental_financial_facts", ["instrument_id", "concept", "period_end"])

    op.create_table(
        "fundamental_shareholding_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("fundamental_companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_filing_id", sa.Integer(), sa.ForeignKey("fundamental_filings.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("quarter_label", sa.String(length=24), nullable=False),
        sa.Column("promoter_pct", sa.Numeric(8, 4), nullable=False),
        sa.Column("promoter_pledge_pct", sa.Numeric(8, 4), nullable=True),
        sa.Column("fii_pct", sa.Numeric(8, 4), nullable=True),
        sa.Column("dii_pct", sa.Numeric(8, 4), nullable=True),
        sa.Column("public_pct", sa.Numeric(8, 4), nullable=True),
        sa.Column("other_pct", sa.Numeric(8, 4), nullable=True),
        sa.Column("total_shares", sa.BigInteger(), nullable=True),
        sa.Column("source_url", sa.String(length=512), nullable=False),
        sa.Column("source_name", sa.String(length=128), nullable=False),
        sa.Column("publication_date", sa.Date(), nullable=False),
        sa.Column("retrieval_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verification_status", sa.String(length=24), nullable=False, server_default="UNVERIFIED"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("company_id", "as_of_date", "source_filing_id", name="uq_fundamental_shareholding_snap"),
    )
    op.create_index("ix_fundamental_shareholding_inst_date", "fundamental_shareholding_snapshots", ["instrument_id", "as_of_date"])

    op.create_table(
        "fundamental_material_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("fundamental_companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_filing_id", sa.Integer(), sa.ForeignKey("fundamental_filings.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event_category", sa.String(length=64), nullable=False),
        sa.Column("headline", sa.String(length=512), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("publication_date", sa.Date(), nullable=False),
        sa.Column("retrieval_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_url", sa.String(length=512), nullable=False),
        sa.Column("source_name", sa.String(length=128), nullable=False),
        sa.Column("document_identifier", sa.String(length=128), nullable=False),
        sa.Column("verification_status", sa.String(length=24), nullable=False, server_default="UNVERIFIED"),
        sa.Column("is_material", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("company_id", "document_identifier", name="uq_fundamental_event_doc"),
    )
    op.create_index("ix_fundamental_events_inst_pub", "fundamental_material_events", ["instrument_id", "publication_date"])

    op.create_table(
        "fundamental_research_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("trigger_source", sa.String(length=64), nullable=False, server_default="manual"),
        sa.Column("state", sa.String(length=24), nullable=False, server_default="PENDING"),
        sa.Column("specialist_roles", sa.JSON(), nullable=False),
        sa.Column("jury_role", sa.String(length=32), nullable=False, server_default="permanent_jury"),
        sa.Column("data_classification", sa.String(length=32), nullable=False, server_default="PUBLIC"),
        sa.Column("access_scope", sa.String(length=24), nullable=False, server_default="TEAM"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("run_id", name="uq_fundamental_runs_run_id"),
    )
    op.create_index("ix_fundamental_runs_inst_state", "fundamental_research_runs", ["instrument_id", "state"])


def downgrade() -> None:
    op.drop_index("ix_fundamental_runs_inst_state", table_name="fundamental_research_runs")
    op.drop_table("fundamental_research_runs")
    op.drop_index("ix_fundamental_events_inst_pub", table_name="fundamental_material_events")
    op.drop_table("fundamental_material_events")
    op.drop_index("ix_fundamental_shareholding_inst_date", table_name="fundamental_shareholding_snapshots")
    op.drop_table("fundamental_shareholding_snapshots")
    op.drop_index("ix_fundamental_facts_inst_concept", table_name="fundamental_financial_facts")
    op.drop_table("fundamental_financial_facts")
    op.drop_table("fundamental_financial_periods")
    op.drop_table("fundamental_filing_documents")
    op.drop_index("ix_fundamental_filings_inst_pub", table_name="fundamental_filings")
    op.drop_table("fundamental_filings")
    op.drop_index("ix_fundamental_companies_nse_symbol", table_name="fundamental_companies")
    op.drop_index("ix_fundamental_companies_isin", table_name="fundamental_companies")
    op.drop_table("fundamental_companies")
    op.drop_index("ix_fundamental_sources_code", table_name="fundamental_sources")
    op.drop_table("fundamental_sources")
