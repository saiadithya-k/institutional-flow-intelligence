"""Validation and normalization helpers for SEC CIKs, accession numbers, and IDs."""

import re

_ACCESSION_RE = re.compile(r"^\d{10}-\d{2}-\d{6}$")
_CUSIP_RE = re.compile(r"^[A-Z0-9]{9}$")
_FIGI_RE = re.compile(r"^BBG[A-Z0-9]{9}$")


class SecValidationError(ValueError):
    """Raised when SEC identifiers or filing payloads fail validation."""


def normalize_cik(raw_cik: str | int) -> str:
    """Normalize CIK to 10-digit zero-padded string preserving leading zeros."""
    digits = str(raw_cik).strip()
    if digits.upper().startswith("CIK"):
        digits = digits[3:]
    if not digits.isdigit() or len(digits) > 10 or int(digits) <= 0:
        raise SecValidationError(f"Invalid SEC CIK: '{raw_cik}'.")
    return digits.zfill(10)


def validate_accession_number(raw: str) -> str:
    """Validate dashed SEC accession number (##########-##-######)."""
    cleaned = raw.strip()
    if not _ACCESSION_RE.match(cleaned):
        raise SecValidationError(f"Invalid SEC accession number: '{raw}'.")
    return cleaned


def accession_to_archive_path(accession_number: str) -> str:
    """Strip dashes from a validated accession number for EDGAR archive URLs."""
    validated = validate_accession_number(accession_number)
    return validated.replace("-", "")


def build_filing_archive_url(
    *,
    web_base_url: str,
    cik: str,
    accession_number: str,
    primary_document: str | None = None,
) -> str:
    """Construct official EDGAR Archives URL without mutating stored accession number."""
    cik_int = str(int(normalize_cik(cik)))
    acc_no_dash = accession_to_archive_path(accession_number)
    base = f"{web_base_url.rstrip('/')}/Archives/edgar/data/{cik_int}/{acc_no_dash}"
    if primary_document:
        return f"{base}/{primary_document.strip().lstrip('/')}"
    return f"{base}/index.json"


def validate_cusip(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip().upper()
    if not cleaned:
        return None
    if not _CUSIP_RE.match(cleaned):
        raise SecValidationError(f"Invalid CUSIP format: '{raw}'.")
    return cleaned


def validate_figi(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip().upper()
    if not cleaned:
        return None
    if not _FIGI_RE.match(cleaned):
        raise SecValidationError(f"Invalid FIGI format: '{raw}'.")
    return cleaned

