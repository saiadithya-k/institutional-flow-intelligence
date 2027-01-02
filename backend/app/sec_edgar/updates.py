"""Loads new SEC filings, and the figures in new financial reports, for the US stocks IFI knows, once a day."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.entitlements.policy import DataAccessPolicyService
from app.intelligence.sec_facts import ALL_TAGS
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.providers.sec_edgar.provider import SecEdgarProvider
from app.market_data.providers.sec_edgar.validators import normalize_cik
from app.sec_edgar.ingestion import SecIngestionService
from app.sec_edgar.models import SecFiling, SecFilingIngestionRun, SecXbrlFact

UPDATE_EVERY = timedelta(hours=24)
FORMS = [
    "10-K", "10-Q", "8-K", "4", "10-K/A", "10-Q/A", "8-K/A", "NT 10-K", "NT 10-Q",
    "SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A",
    "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A",
]


async def update_sec_filings(
    factory: async_sessionmaker[AsyncSession],
    *,
    provider: SecEdgarProvider,
    settings: Settings,
    policy_service: DataAccessPolicyService,
) -> SecFilingIngestionRun | None:
    """Load the filing lists, unless that was done in the last day."""
    async with factory() as session:
        recent = await session.scalars(
            select(SecFilingIngestionRun).where(
                SecFilingIngestionRun.sync_type == "FILINGS",
                SecFilingIngestionRun.status.in_(("COMPLETED", "PARTIAL_FAILURE")),
                SecFilingIngestionRun.started_at > datetime.now(timezone.utc) - UPDATE_EVERY,
            )
        )
        if any((run.metadata_json or {}).get("daily") for run in recent):
            return None
        ciks = list(settings.SEC_EDGAR_WATCHLIST_CIKS)
        if not ciks:
            symbols = set(
                await session.scalars(
                    select(Instrument.symbol)
                    .join(Exchange, Instrument.exchange_id == Exchange.id)
                    .where(Exchange.exchange_code.in_(("NASDAQ", "NYSE")), Instrument.asset_class == "EQUITY")
                )
            )
            catalogue = await provider.fetch_company_tickers_catalogue()
            ciks = sorted(
                {normalize_cik(e["cik_str"]) for e in catalogue if str(e["ticker"]).strip().upper() in symbols}
            )
        if not ciks:
            return None
        service = SecIngestionService(
            session=session, provider=provider, settings=settings, policy_service=policy_service
        )
        run = await service.sync_filings(ciks=ciks, form_types=FORMS, sync_xbrl=False)
        run.metadata_json = {**(run.metadata_json or {}), "daily": True}
        await session.commit()
        run_id = run.id
        # The figures are large, so they are loaded only for companies with a new annual or quarterly report.
        for cik in await _ciks_with_new_reports(session, ciks):
            await service.sync_filings(ciks=[cik], form_types=["10-K"], sync_xbrl=True, xbrl_concepts=set(ALL_TAGS))
        return await session.get(SecFilingIngestionRun, run_id, populate_existing=True)


async def _ciks_with_new_reports(session: AsyncSession, ciks: list[str]) -> list[str]:
    reported = dict(
        (
            await session.execute(
                select(SecFiling.cik, func.max(SecFiling.filing_date))
                .where(SecFiling.cik.in_(ciks), SecFiling.form_type.in_(("10-K", "10-Q", "10-K/A", "10-Q/A")))
                .group_by(SecFiling.cik)
            )
        ).all()
    )
    loaded = dict(
        (
            await session.execute(
                select(SecXbrlFact.cik, func.max(SecXbrlFact.filed_date))
                .where(SecXbrlFact.cik.in_(ciks))
                .group_by(SecXbrlFact.cik)
            )
        ).all()
    )
    return sorted(cik for cik, filed in reported.items() if cik not in loaded or loaded[cik] < filed)
