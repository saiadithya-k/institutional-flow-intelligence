"""SecEdgarProvider implementing ReferenceDataProvider for SEC public filings."""

from datetime import date, datetime, timezone
import time
from typing import Any

from app.core.config import Settings
from app.market_data.providers.reference import ReferenceDataProvider
from app.market_data.providers.sec_edgar.client import SecEdgarClient
from app.market_data.providers.sec_edgar.constants import SEC_EDGAR_PROVIDER_CODE
from app.market_data.providers.sec_edgar.rate_limiter import SharedSecRateLimiter
from app.market_data.providers.sec_edgar.schemas import (
    SecSubmissionCompany,
    SecSubmissionFiling,
    SecSubmissionTicker,
    SecXbrlFactItem,
)
from app.market_data.providers.sec_edgar.validators import (
    build_filing_archive_url,
    normalize_cik,
    validate_accession_number,
)
from app.market_data.providers.sec_edgar.xbrl_parser import parse_company_facts


def _parse_filing_arrays(
    *,
    cik: str,
    web_base_url: str,
    block: dict[str, Any],
) -> list[SecSubmissionFiling]:
    """Parse SEC submissions compact columnar arrays into SecSubmissionFiling records."""
    acc_list = block.get("accessionNumber") or []
    forms = block.get("form") or []
    filing_dates = block.get("filingDate") or []
    report_dates = block.get("reportDate") or []
    acceptance_dts = block.get("acceptanceDateTime") or []
    primary_docs = block.get("primaryDocument") or []
    primary_descs = block.get("primaryDocDescription") or []
    sizes = block.get("size") or []
    file_numbers = block.get("fileNumber") or []
    items_list = block.get("items") or []

    filings: list[SecSubmissionFiling] = []
    for idx, raw_acc in enumerate(acc_list):
        try:
            acc = validate_accession_number(str(raw_acc))
            fdate = date.fromisoformat(str(filing_dates[idx])[:10])
        except (IndexError, ValueError):
            continue

        form = str(forms[idx]).strip() if idx < len(forms) else "UNKNOWN"
        rep_raw = report_dates[idx] if idx < len(report_dates) else None
        rep_date = date.fromisoformat(str(rep_raw)[:10]) if rep_raw else None

        acc_dt_raw = acceptance_dts[idx] if idx < len(acceptance_dts) else None
        accepted_at: datetime | None = None
        if acc_dt_raw:
            try:
                dt = datetime.fromisoformat(str(acc_dt_raw).replace("Z", "+00:00"))
                accepted_at = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except ValueError:
                accepted_at = None

        pdoc = primary_docs[idx] if idx < len(primary_docs) else None
        pdesc = primary_descs[idx] if idx < len(primary_descs) else None
        fsize = int(sizes[idx]) if idx < len(sizes) and sizes[idx] is not None else None
        fnum = file_numbers[idx] if idx < len(file_numbers) else None
        raw_items = items_list[idx] if idx < len(items_list) else []
        items = (
            [str(x) for x in raw_items]
            if isinstance(raw_items, list)
            else ([str(raw_items)] if raw_items else [])
        )

        filings.append(
            SecSubmissionFiling(
                accession_number=acc,
                cik=cik,
                form_type=form,
                filing_date=fdate,
                report_date=rep_date,
                accepted_at=accepted_at,
                primary_document=str(pdoc) if pdoc else None,
                primary_doc_description=str(pdesc) if pdesc else None,
                filing_size=fsize,
                file_number=str(fnum) if fnum else None,
                items=items,
                is_amendment=form.upper().endswith("/A"),
                filing_url=build_filing_archive_url(
                    web_base_url=web_base_url,
                    cik=cik,
                    accession_number=acc,
                    primary_document=str(pdoc) if pdoc else None,
                ),
            )
        )
    return filings


class SecEdgarProvider(ReferenceDataProvider):
    """Public SEC EDGAR provider (never submits filings or places orders)."""

    def __init__(
        self,
        settings: Settings,
        rate_limiter: SharedSecRateLimiter | None = None,
        client: SecEdgarClient | None = None,
    ) -> None:
        self.settings = settings
        self.rate_limiter = rate_limiter or SharedSecRateLimiter(
            settings.SEC_EDGAR_MAX_REQUESTS_PER_SECOND
        )
        self.client = client or SecEdgarClient(
            user_agent=settings.SEC_EDGAR_USER_AGENT,
            contact_email=settings.SEC_EDGAR_CONTACT_EMAIL,
            data_base_url=settings.SEC_EDGAR_DATA_BASE_URL,
            web_base_url=settings.SEC_EDGAR_WEB_BASE_URL,
            timeout_seconds=settings.SEC_EDGAR_REQUEST_TIMEOUT_SECONDS,
            max_retries=settings.SEC_EDGAR_MAX_RETRIES,
            rate_limiter=self.rate_limiter,
        )

    @property
    def provider_code(self) -> str:
        return SEC_EDGAR_PROVIDER_CODE

    def capabilities(self) -> dict[str, Any]:
        return {
            "provider_code": SEC_EDGAR_PROVIDER_CODE,
            "provider_name": "SEC EDGAR Public Filings & Ownership Disclosures",
            "is_enabled": self.settings.SEC_EDGAR_ENABLED,
            "user_agent_configured": self.client.has_valid_user_agent,
            "max_requests_per_second": self.rate_limiter.max_requests_per_second,
            "supports_xbrl": True,
            "supports_13f": True,
            "supports_13dg": True,
            "supports_form4": True,
        }

    async def health_check(self) -> dict[str, Any]:
        if not self.settings.SEC_EDGAR_ENABLED:
            return {
                "provider_code": SEC_EDGAR_PROVIDER_CODE,
                "enabled": False,
                "configured": self.client.has_valid_user_agent,
                "healthy": False,
                "message": "SEC EDGAR provider is disabled (SEC_EDGAR_ENABLED=false).",
            }
        if not self.client.has_valid_user_agent:
            return {
                "provider_code": SEC_EDGAR_PROVIDER_CODE,
                "enabled": True,
                "configured": False,
                "healthy": False,
                "message": "SEC_EDGAR_USER_AGENT and SEC_EDGAR_CONTACT_EMAIL are not configured.",
            }
        start = time.perf_counter()
        try:
            await self.client.get_company_tickers()
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {
                "provider_code": SEC_EDGAR_PROVIDER_CODE,
                "enabled": True,
                "configured": True,
                "healthy": True,
                "latency_ms": latency_ms,
                "message": "OK",
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {
                "provider_code": SEC_EDGAR_PROVIDER_CODE,
                "enabled": True,
                "configured": True,
                "healthy": False,
                "latency_ms": latency_ms,
                "message": str(exc),
            }

    async def fetch_company_submissions(
        self,
        cik: str | int,
        *,
        include_historical_files: bool = False,
        max_historical_files: int = 2,
    ) -> tuple[SecSubmissionCompany, list[SecSubmissionFiling]]:
        """Fetch company metadata and filings from /submissions/CIK##########.json."""
        norm_cik = normalize_cik(cik)
        data = await self.client.get_company_submissions(norm_cik)

        tickers_raw = data.get("tickers") or []
        exchanges_raw = data.get("exchanges") or []
        tickers = [
            SecSubmissionTicker(
                ticker=str(t).strip().upper(),
                exchange=(
                    str(exchanges_raw[idx]).strip().upper()
                    if idx < len(exchanges_raw) and exchanges_raw[idx]
                    else "UNKNOWN"
                ),
            )
            for idx, t in enumerate(tickers_raw)
            if str(t).strip()
        ]

        filings_obj = data.get("filings") or {}
        recent = filings_obj.get("recent") or {}
        files_meta = filings_obj.get("files") or []
        hist_files = [str(f["name"]) for f in files_meta if isinstance(f, dict) and f.get("name")]

        company = SecSubmissionCompany(
            cik=norm_cik,
            company_name=str(data.get("name") or f"CIK {norm_cik}").strip(),
            sic=str(data["sic"]) if data.get("sic") else None,
            sic_description=data.get("sicDescription"),
            fiscal_year_end=data.get("fiscalYearEnd"),
            state_of_incorporation=data.get("stateOfIncorporation"),
            entity_type=data.get("entityType"),
            tickers=tickers,
            former_names=list(data.get("formerNames") or []),
            historical_files=hist_files,
            raw_metadata={
                "category": data.get("category"),
                "ein": data.get("ein"),
                "flags": data.get("flags"),
            },
        )

        filings = _parse_filing_arrays(
            cik=norm_cik,
            web_base_url=self.client.web_base_url,
            block=recent,
        )

        if include_historical_files and hist_files:
            for fname in hist_files[:max_historical_files]:
                hist_block = await self.client.get_submissions_file(fname)
                filings.extend(
                    _parse_filing_arrays(
                        cik=norm_cik,
                        web_base_url=self.client.web_base_url,
                        block=hist_block,
                    )
                )

        return company, filings

    async def fetch_company_facts(
        self,
        cik: str | int,
        *,
        taxonomies: set[str] | None = None,
        concepts: set[str] | None = None,
    ) -> list[SecXbrlFactItem]:
        data = await self.client.get_company_facts(cik)
        return parse_company_facts(data, taxonomies=taxonomies, concepts=concepts)

    async def fetch_company_tickers_catalogue(self) -> list[dict[str, Any]]:
        data = await self.client.get_company_tickers()
        return list(data.values()) if isinstance(data, dict) else list(data)

    async def fetch_filing_document(self, url: str) -> str:
        return await self.client.fetch_archive_text(url)

