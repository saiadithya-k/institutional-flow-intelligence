"""Effective-dated instrument-to-sector classification registry with provenance."""

from datetime import datetime, timezone

from app.market_data.aggregation.schemas import SectorClassificationRecord

UNCLASSIFIED_SECTOR_ID = "UNCLASSIFIED"
UNCLASSIFIED_SECTOR_NAME = "Unclassified"


def _to_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _intervals_overlap(
    a_start: datetime,
    a_end: datetime | None,
    b_start: datetime,
    b_end: datetime | None,
) -> bool:
    if a_end is not None and _to_utc(a_end) <= _to_utc(b_start):
        return False
    if b_end is not None and _to_utc(b_end) <= _to_utc(a_start):
        return False
    return True


class SectorClassificationRegistry:
    """Stores market-specific, effective-dated sector classifications without silent overwrites."""

    def __init__(self) -> None:
        self._records: list[SectorClassificationRecord] = []

    def register(self, record: SectorClassificationRecord) -> SectorClassificationRecord:
        """Register a classification, rejecting overlapping active intervals for the same instrument."""
        eff_from = _to_utc(record.effective_from)
        eff_to = _to_utc(record.effective_to) if record.effective_to else None
        if eff_to is not None and eff_to <= eff_from:
            raise ValueError("effective_to must be strictly after effective_from.")

        key = record.provider_instrument_key.strip()
        mkt = record.market.strip().upper()
        for existing in self._records:
            if (
                existing.provider_instrument_key == key
                and existing.market == mkt
                and existing.is_active
                and record.is_active
                and _intervals_overlap(existing.effective_from, existing.effective_to, eff_from, eff_to)
            ):
                raise ValueError(
                    f"Conflicting active sector classification for {key} ({mkt}) overlapping {eff_from.isoformat()}."
                )

        stored = record.model_copy(
            update={
                "provider_instrument_key": key,
                "market": mkt,
                "effective_from": eff_from,
                "effective_to": eff_to,
            }
        )
        self._records.append(stored)
        return stored

    def resolve_as_of(
        self,
        *,
        provider_instrument_key: str,
        market: str,
        as_of: datetime,
    ) -> SectorClassificationRecord | None:
        """Resolve active classification as of `as_of` UTC timestamp (returns None if UNCLASSIFIED)."""
        ts = _to_utc(as_of)
        key = provider_instrument_key.strip()
        mkt = market.strip().upper()
        matches = [
            r
            for r in self._records
            if r.provider_instrument_key == key
            and r.market == mkt
            and r.is_active
            and r.effective_from <= ts
            and (r.effective_to is None or ts < r.effective_to)
        ]
        if not matches:
            return None
        return max(matches, key=lambda r: r.effective_from)

    def list_records(self, *, market: str | None = None) -> list[SectorClassificationRecord]:
        if market:
            mkt = market.strip().upper()
            return [r for r in self._records if r.market == mkt]
        return list(self._records)
