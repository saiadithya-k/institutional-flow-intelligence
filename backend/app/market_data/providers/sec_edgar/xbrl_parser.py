"""Parsers for SEC EDGAR XBRL companyfacts and companyconcept JSON payloads."""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.market_data.providers.sec_edgar.schemas import SecXbrlFactItem
from app.market_data.providers.sec_edgar.validators import (
    normalize_cik,
    validate_accession_number,
)


def _opt_date(raw: Any) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError:
        return None


def parse_company_facts(
    payload: dict[str, Any],
    *,
    taxonomies: set[str] | None = None,
    concepts: set[str] | None = None,
) -> list[SecXbrlFactItem]:
    """Parse /api/xbrl/companyfacts/CIK##########.json preserving taxonomy, unit, and accession."""
    cik = normalize_cik(payload["cik"])
    facts_root = payload.get("facts") or {}
    parsed: list[SecXbrlFactItem] = []

    for taxonomy, concept_map in facts_root.items():
        if taxonomies and taxonomy not in taxonomies:
            continue
        if not isinstance(concept_map, dict):
            continue
        for concept, concept_data in concept_map.items():
            if concepts and concept not in concepts:
                continue
            label = concept_data.get("label")
            units_map = concept_data.get("units") or {}
            for unit, entries in units_map.items():
                for entry in entries:
                    acc_raw = entry.get("accn")
                    filed_raw = entry.get("filed")
                    val_raw = entry.get("val")
                    if not acc_raw or not filed_raw or val_raw is None:
                        continue
                    try:
                        acc = validate_accession_number(str(acc_raw))
                        filed_d = date.fromisoformat(str(filed_raw)[:10])
                        val_dec = Decimal(str(val_raw))
                    except (ValueError, InvalidOperation):
                        continue

                    start_d = _opt_date(entry.get("start"))
                    end_d = _opt_date(entry.get("end"))
                    period_key = f"{start_d.isoformat() if start_d else 'instant'}:{end_d.isoformat() if end_d else 'none'}"

                    parsed.append(
                        SecXbrlFactItem(
                            cik=cik,
                            accession_number=acc,
                            taxonomy=taxonomy,
                            concept=concept,
                            label=label,
                            unit=unit,
                            period_key=period_key,
                            value=val_dec,
                            start_date=start_d,
                            end_date=end_d,
                            filed_date=filed_d,
                            fiscal_year=int(entry["fy"]) if entry.get("fy") is not None else None,
                            fiscal_period=entry.get("fp"),
                            frame=entry.get("frame"),
                            raw_metadata=entry,
                        )
                    )
    return parsed

