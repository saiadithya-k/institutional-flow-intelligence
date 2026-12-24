"""Safe pure-Python document & structured evidence extractors (PDF, HTML, plain text)."""

from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
import re
from uuid import UUID
import zlib

from app.fundamental.evidence.enums import (
    DocumentFormat,
    EvidenceSectionCategory,
    EvidenceVerificationState,
    ExtractionMethod,
)
from app.fundamental.evidence.schemas import (
    ExtractedEvidenceField,
    ExtractedPageText,
    ExtractedTable,
)


class _SafeHtmlParser(HTMLParser):
    """Strips active tags (script/style/iframe/object) and extracts text + tables."""

    _IGNORED_TAGS = {"script", "style", "iframe", "object", "embed", "noscript"}

    def __init__(self) -> None:
        super().__init__()
        self._ignore_depth = 0
        self._in_table = False
        self._in_row = False
        self._in_cell = False
        self._is_header_cell = False
        self.text_parts: list[str] = []
        self.tables: list[ExtractedTable] = []
        self._curr_headers: list[str] = []
        self._curr_rows: list[list[str]] = []
        self._curr_row: list[str] = []
        self._curr_cell: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._IGNORED_TAGS:
            self._ignore_depth += 1
            return
        if self._ignore_depth > 0:
            return
        if t == "table":
            self._in_table = True
            self._curr_headers = []
            self._curr_rows = []
        elif t == "tr" and self._in_table:
            self._in_row = True
            self._curr_row = []
        elif t in ("td", "th") and self._in_row:
            self._in_cell = True
            self._is_header_cell = t == "th"
            self._curr_cell = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._IGNORED_TAGS and self._ignore_depth > 0:
            self._ignore_depth -= 1
            return
        if self._ignore_depth > 0:
            return
        if t in ("td", "th") and self._in_cell:
            cell_txt = " ".join("".join(self._curr_cell).split())
            self._curr_row.append(cell_txt)
            self._in_cell = False
        elif t == "tr" and self._in_row:
            if self._curr_row:
                if not self._curr_headers and self._is_header_cell:
                    self._curr_headers = self._curr_row
                else:
                    self._curr_rows.append(self._curr_row)
            self._in_row = False
        elif t == "table" and self._in_table:
            self.tables.append(
                ExtractedTable(
                    table_index=len(self.tables),
                    page_or_section=f"HTML Table #{len(self.tables) + 1}",
                    headers=self._curr_headers,
                    rows=self._curr_rows,
                )
            )
            self._in_table = False

    def handle_data(self, data: str) -> None:
        if self._ignore_depth > 0:
            return
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._in_cell:
            self._curr_cell.append(cleaned)
        else:
            self.text_parts.append(cleaned)


def extract_html(raw_bytes: bytes) -> tuple[list[ExtractedPageText], list[ExtractedTable]]:
    html_str = raw_bytes.decode("utf-8", errors="replace")
    parser = _SafeHtmlParser()
    parser.feed(html_str)
    parser.close()
    text = "\n".join(parser.text_parts)
    pages = [ExtractedPageText(page_number=1, section_name="HTML Body", text=text)]
    return pages, parser.tables


def _extract_pdf_text_operators(stream_bytes: bytes) -> str:
    txt = stream_bytes.decode("latin-1", errors="ignore")
    # Match (...) Tj and [(...)] TJ PDF text operators safely
    parts: list[str] = []
    for m in re.finditer(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", txt):
        parts.append(m.group(1).replace(r"\(", "(").replace(r"\)", ")"))
    for m in re.finditer(r"\[(.*?)\]\s*TJ", txt, flags=re.DOTALL):
        inner = m.group(1)
        sub = [s.group(1) for s in re.finditer(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)", inner)]
        if sub:
            parts.append("".join(sub))
    return " ".join(parts).strip()


def extract_pdf(raw_bytes: bytes) -> tuple[list[ExtractedPageText], list[ExtractedTable]]:
    if not raw_bytes.lstrip().startswith(b"%PDF"):
        raise ValueError("Invalid PDF header; expected %PDF.")
    pages: list[ExtractedPageText] = []
    # Decompress any FlateDecode streams or inspect raw streams safely (no JS/macro execution)
    for idx, match in enumerate(re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw_bytes, flags=re.DOTALL), start=1):
        chunk = match.group(1)
        text = ""
        try:
            decompressed = zlib.decompress(chunk)
            text = _extract_pdf_text_operators(decompressed)
        except Exception:
            text = _extract_pdf_text_operators(chunk)
        if text:
            pages.append(ExtractedPageText(page_number=len(pages) + 1, section_name=f"PDF Page {len(pages) + 1}", text=text))
    if not pages:
        # Fallback plain ASCII scan for minimal uncompressed PDFs
        fallback = _extract_pdf_text_operators(raw_bytes)
        if fallback:
            pages.append(ExtractedPageText(page_number=1, section_name="PDF Page 1", text=fallback))
    return pages, []


def extract_plain_text(raw_bytes: bytes) -> tuple[list[ExtractedPageText], list[ExtractedTable]]:
    text = raw_bytes.decode("utf-8", errors="replace").strip()
    return [ExtractedPageText(page_number=1, section_name="Plain Text Body", text=text)], []


_CONCEPT_PATTERNS: list[tuple[re.Pattern[str], EvidenceSectionCategory, str]] = [
    (re.compile(r"(?:Revenue from Operations|Total Revenue|Revenue)\s*[:\-]?\s*(?:INR|Rs\.?)?\s*([\d,]+\.?\d*)", re.I), EvidenceSectionCategory.REVENUE_EXPENSE, "REVENUE"),
    (re.compile(r"(?:Operating Profit|EBIT)\s*[:\-]?\s*(?:INR|Rs\.?)?\s*([\d,]+\.?\d*)", re.I), EvidenceSectionCategory.PROFIT_LOSS, "OPERATING_PROFIT"),
    (re.compile(r"(?:Net Profit|Profit After Tax|PAT)\s*[:\-]?\s*(?:INR|Rs\.?)?\s*([\d,]+\.?\d*)", re.I), EvidenceSectionCategory.PROFIT_LOSS, "NET_PROFIT"),
    (re.compile(r"(?:Total Assets)\s*[:\-]?\s*(?:INR|Rs\.?)?\s*([\d,]+\.?\d*)", re.I), EvidenceSectionCategory.BALANCE_SHEET, "TOTAL_ASSETS"),
    (re.compile(r"(?:Operating Cash Flow|CFO)\s*[:\-]?\s*(?:INR|Rs\.?)?\s*([\d,]+\.?\d*)", re.I), EvidenceSectionCategory.CASH_FLOW, "OPERATING_CASH_FLOW"),
    (re.compile(r"(?:Promoter Shareholding|Promoters)\s*[:\-]?\s*([\d,]+\.?\d*)\s*%", re.I), EvidenceSectionCategory.SHAREHOLDING, "PROMOTER_PCT"),
]

_PERIOD_PATTERN = re.compile(r"\b(FY\s*20\d{2}|Q[1-4]\s*FY\s*20\d{2})\b", re.I)
_RISK_PATTERN = re.compile(r"(?:Contingent Liabilit(?:y|ies)|Risk Factor|Litigation)\s*[:\-]\s*(.+)", re.I)
_COMMENTARY_PATTERN = re.compile(r"(?:Management Commentary|Outlook)\s*[:\-]\s*(.+)", re.I)


def _to_decimal(val: str) -> Decimal | None:
    try:
        return Decimal(val.replace(",", "").strip())
    except InvalidOperation:
        return None


def extract_structured_fields(
    *,
    document_id: UUID,
    doc_format: DocumentFormat,
    pages: list[ExtractedPageText],
    tables: list[ExtractedTable],
    default_currency: str = "INR",
    default_unit: str = "INR_CRORES",
) -> list[ExtractedEvidenceField]:
    fields: list[ExtractedEvidenceField] = []
    full_text = "\n".join(p.text for p in pages)
    period_match = _PERIOD_PATTERN.search(full_text)
    detected_period = period_match.group(1).replace(" ", "").upper() if period_match else None

    for page in pages:
        for pat, cat, concept in _CONCEPT_PATTERNS:
            for m in pat.finditer(page.text):
                raw_val = m.group(1)
                fields.append(
                    ExtractedEvidenceField(
                        category=cat,
                        concept=concept,
                        extracted_value=raw_val.replace(",", ""),
                        numeric_value=_to_decimal(raw_val),
                        original_text_or_table_ref=m.group(0)[:240],
                        document_id=document_id,
                        page_or_section=f"Page {page.page_number} ({page.section_name})",
                        reporting_period=detected_period,
                        unit="PERCENT" if concept == "PROMOTER_PCT" else default_unit,
                        currency=default_currency,
                        extraction_method=(
                            ExtractionMethod.PDF_TEXT_EXTRACTOR
                            if doc_format == DocumentFormat.PDF
                            else (
                                ExtractionMethod.HTML_TEXT_PARSER
                                if doc_format == DocumentFormat.HTML
                                else ExtractionMethod.PLAIN_TEXT_PARSER
                            )
                        ),
                        extraction_confidence=0.85,
                        verification_status=EvidenceVerificationState.EXTRACTED,
                    )
                )

        for m in _RISK_PATTERN.finditer(page.text):
            fields.append(
                ExtractedEvidenceField(
                    category=EvidenceSectionCategory.RISK_CONTINGENT_LIABILITY,
                    concept="CONTINGENT_LIABILITY_OR_RISK",
                    extracted_value=m.group(1).strip()[:300],
                    original_text_or_table_ref=m.group(0)[:300],
                    document_id=document_id,
                    page_or_section=f"Page {page.page_number} ({page.section_name})",
                    reporting_period=detected_period,
                    extraction_method=ExtractionMethod.REGEX_STRUCTURED,
                    extraction_confidence=0.75,
                )
            )
        for m in _COMMENTARY_PATTERN.finditer(page.text):
            fields.append(
                ExtractedEvidenceField(
                    category=EvidenceSectionCategory.MANAGEMENT_COMMENTARY,
                    concept="MANAGEMENT_COMMENTARY",
                    extracted_value=m.group(1).strip()[:300],
                    original_text_or_table_ref=m.group(0)[:300],
                    document_id=document_id,
                    page_or_section=f"Page {page.page_number} ({page.section_name})",
                    reporting_period=detected_period,
                    extraction_method=ExtractionMethod.REGEX_STRUCTURED,
                    extraction_confidence=0.75,
                )
            )

    for tbl in tables:
        for r_idx, row in enumerate(tbl.rows):
            if len(row) >= 2:
                label = row[0].strip()
                val_str = row[1].strip()
                num = _to_decimal(val_str)
                if label and num is not None:
                    fields.append(
                        ExtractedEvidenceField(
                            category=EvidenceSectionCategory.FINANCIAL_STATEMENT_ITEM,
                            concept=label.upper().replace(" ", "_")[:64],
                            extracted_value=str(num),
                            numeric_value=num,
                            original_text_or_table_ref=f"{tbl.page_or_section} Row {r_idx + 1}: {' | '.join(row)}",
                            document_id=document_id,
                            page_or_section=f"{tbl.page_or_section} (Row {r_idx + 1})",
                            reporting_period=detected_period,
                            unit=default_unit,
                            currency=default_currency,
                            extraction_method=ExtractionMethod.HTML_TABLE_PARSER,
                            extraction_confidence=0.90,
                        )
                    )
    return fields
