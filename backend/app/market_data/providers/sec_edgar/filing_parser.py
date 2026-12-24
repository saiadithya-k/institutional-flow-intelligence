"""Parsers for Form 13F XML, Form 4 XML, and Schedule 13D/13G disclosures."""

from datetime import date
from decimal import Decimal, InvalidOperation
import re
import xml.etree.ElementTree as ET

from app.market_data.providers.sec_edgar.schemas import (
    Sec13DGDisclosureItem,
    Sec13FHoldingItem,
    SecForm4TransactionItem,
)
from app.market_data.providers.sec_edgar.validators import (
    SecValidationError,
    normalize_cik,
    validate_cusip,
    validate_figi,
)


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _find_text(elem: ET.Element, *names: str) -> str | None:
    target = set(names)
    for child in elem.iter():
        if _strip_ns(child.tag) in target:
            for sub in child:
                if _strip_ns(sub.tag) == "value" and sub.text and sub.text.strip():
                    return sub.text.strip()
            if child.text is not None:
                text = child.text.strip()
                if text:
                    return text
    return None


def _to_decimal(raw: str | None) -> Decimal | None:
    if raw is None or not raw.strip():
        return None
    try:
        return Decimal(raw.strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def _parse_date(raw: str | None) -> date | None:
    if not raw or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError:
        return None


def parse_13f_information_table_xml(xml_text: str) -> list[Sec13FHoldingItem]:
    """Parse official SEC Form 13F informationTable XML."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise SecValidationError(f"Malformed 13F XML: {exc}") from exc

    holdings: list[Sec13FHoldingItem] = []
    for elem in root.iter():
        if _strip_ns(elem.tag) != "infoTable":
            continue
        issuer = _find_text(elem, "nameOfIssuer")
        title = _find_text(elem, "titleOfClass")
        cusip_raw = _find_text(elem, "cusip")
        val_raw = _find_text(elem, "value")
        if not issuer or not title or not cusip_raw or not val_raw:
            raise SecValidationError("Incomplete infoTable entry in 13F XML.")

        cusip = validate_cusip(cusip_raw) or cusip_raw.upper()
        figi_raw = _find_text(elem, "figi")
        figi = validate_figi(figi_raw) if figi_raw else None
        val_dec = _to_decimal(val_raw)
        if val_dec is None:
            raise SecValidationError(f"Invalid 13F value: {val_raw!r}")

        shrs_dec = _to_decimal(_find_text(elem, "sshPrnamt")) or Decimal("0")
        amt_type = _find_text(elem, "sshPrnamtType") or "SH"

        holdings.append(
            Sec13FHoldingItem(
                issuer_name=issuer,
                title_of_class=title,
                cusip=cusip,
                figi=figi,
                value_reported=val_dec,
                value_units="USD_AS_REPORTED",
                shares_or_principal=shrs_dec,
                amount_type=amt_type,
                put_call=_find_text(elem, "putCall"),
                investment_discretion=_find_text(elem, "investmentDiscretion"),
                other_manager=_find_text(elem, "otherManager"),
                voting_sole=_to_decimal(_find_text(elem, "Sole")),
                voting_shared=_to_decimal(_find_text(elem, "Shared")),
                voting_none=_to_decimal(_find_text(elem, "None")),
            )
        )
    return holdings


def parse_form4_xml(xml_text: str) -> list[SecForm4TransactionItem]:
    """Parse official SEC Form 4 ownershipDocument XML."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise SecValidationError(f"Malformed Form 4 XML: {exc}") from exc

    issuer_cik_raw = _find_text(root, "issuerCik")
    if not issuer_cik_raw:
        raise SecValidationError("Missing issuerCik in Form 4 XML.")
    issuer_cik = normalize_cik(issuer_cik_raw)
    issuer_name = _find_text(root, "issuerName")

    owner_cik_raw = _find_text(root, "rptOwnerCik")
    owner_cik = normalize_cik(owner_cik_raw) if owner_cik_raw else None
    owner_name = _find_text(root, "rptOwnerName") or "UNKNOWN_REPORTING_OWNER"

    rel = {
        "is_director": _find_text(root, "isDirector") in ("1", "true", "True"),
        "is_officer": _find_text(root, "isOfficer") in ("1", "true", "True"),
        "is_ten_percent_owner": _find_text(root, "isTenPercentOwner") in ("1", "true", "True"),
        "officer_title": _find_text(root, "officerTitle"),
    }

    txs: list[SecForm4TransactionItem] = []
    for is_deriv, tag_name in (
        (False, "nonDerivativeTransaction"),
        (True, "derivativeTransaction"),
    ):
        for tx_el in root.iter():
            if _strip_ns(tx_el.tag) != tag_name:
                continue
            code = _find_text(tx_el, "transactionCode") or "J"
            sec_title = _find_text(tx_el, "securityTitle") or "Common Stock"
            tx_date = _parse_date(_find_text(tx_el, "transactionDate"))
            shares = _to_decimal(_find_text(tx_el, "transactionShares"))
            price = _to_decimal(_find_text(tx_el, "transactionPricePerShare"))
            owned_after = _to_decimal(_find_text(tx_el, "sharesOwnedFollowingTransaction"))
            d_or_i = _find_text(tx_el, "directOrIndirectOwnership") or "D"

            txs.append(
                SecForm4TransactionItem(
                    issuer_cik=issuer_cik,
                    issuer_name=issuer_name,
                    reporting_owner_cik=owner_cik,
                    reporting_owner_name=owner_name,
                    relationship=rel,
                    transaction_date=tx_date,
                    transaction_code=code.upper(),
                    security_title=sec_title,
                    shares=shares,
                    price_per_share=price,
                    shares_owned_after=owned_after,
                    direct_or_indirect=d_or_i.upper(),
                    is_derivative=is_deriv,
                )
            )
    return txs


def parse_schedule_13dg_text(
    text: str, *, form_type: str, fallback_entity: str
) -> Sec13DGDisclosureItem:
    """Best-effort structured parser for Schedule 13D/13G text/XML, marking incomplete if partial."""
    cusip_match = re.search(
        r"CUSIP(?:\s+No\.?)?[\s:.-]{0,10}([A-Z0-9]{9})", text, re.IGNORECASE
    )
    pct_match = re.search(r"(\d{1,3}(?:\.\d{1,2})?)\s*%", text)
    shares_match = re.search(
        r"(?:aggregate\s+amount\s+beneficially\s+owned|amount\s+beneficially\s+owned)[^0-9]{0,30}([\d,]+)",
        text,
        re.IGNORECASE,
    )
    dtype = "SCHEDULE_13D" if "13D" in form_type.upper() else "SCHEDULE_13G"
    pct = _to_decimal(pct_match.group(1)) if pct_match else None
    shares = _to_decimal(shares_match.group(1)) if shares_match else None
    cusip = cusip_match.group(1).upper() if cusip_match else None
    status = "PARSED" if (pct is not None or shares is not None) else "INCOMPLETE"

    return Sec13DGDisclosureItem(
        disclosure_type=dtype,
        reporting_entity_name=fallback_entity,
        cusip=cusip,
        aggregate_shares=shares,
        ownership_percentage=pct,
        extraction_status=status,
    )
