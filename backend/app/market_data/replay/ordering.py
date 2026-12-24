"""Deterministic historical event ordering with duplicate and ambiguity detection."""

from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.market_data.replay.schemas import ReplayEventRecord


@dataclass
class OrderedEventBatch:
    """Result of deterministic historical event ordering."""

    ordered_events: list[ReplayEventRecord] = field(default_factory=list)
    duplicate_event_ids: list[str] = field(default_factory=list)
    rejected_missing_timestamp_ids: list[str] = field(default_factory=list)
    out_of_order_event_ids: list[str] = field(default_factory=list)
    sequence_ambiguity_event_ids: list[str] = field(default_factory=list)


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def build_ordering_key(ev: ReplayEventRecord) -> str:
    """Build a stable string ordering key for checkpointing."""
    assert ev.source_timestamp is not None
    src = _to_utc(ev.source_timestamp).isoformat()
    exch = _to_utc(ev.exchange_timestamp).isoformat() if ev.exchange_timestamp else src
    seq = f"{ev.provider_sequence:018d}" if ev.provider_sequence is not None else "999999999999999999"
    return f"{src}|{exch}|{seq}|{ev.event_id}"


def sort_historical_events(events: list[ReplayEventRecord]) -> OrderedEventBatch:
    """Order persisted historical events deterministically per market.

    Ordering key:
    1. source_timestamp (UTC)
    2. exchange_timestamp (UTC, falling back to source_timestamp when absent)
    3. provider_sequence (present sequences ordered numerically before missing)
    4. event_id (stable tie-breaker)

    Events missing source_timestamp are rejected rather than fabricated.
    Cross-market ordering assumptions are prevented by rejecting mixed-market batches
    unless partitioned first; callers partition by market when needed.
    """
    batch = OrderedEventBatch()
    seen_ids: set[str] = set()
    valid: list[ReplayEventRecord] = []

    markets = {ev.market for ev in events if ev.market}
    if len(markets) > 1:
        raise ValueError(
            f"Cross-market ordering is prohibited in a single batch: {sorted(markets)}"
        )

    last_input_ts: datetime | None = None
    for ev in events:
        if ev.source_timestamp is None:
            batch.rejected_missing_timestamp_ids.append(ev.event_id)
            continue
        if ev.event_id in seen_ids:
            batch.duplicate_event_ids.append(ev.event_id)
            continue
        seen_ids.add(ev.event_id)

        src_utc = _to_utc(ev.source_timestamp)
        if last_input_ts is not None and src_utc < last_input_ts:
            batch.out_of_order_event_ids.append(ev.event_id)
        last_input_ts = max(last_input_ts, src_utc) if last_input_ts else src_utc

        if ev.provider_sequence is None:
            batch.sequence_ambiguity_event_ids.append(ev.event_id)
        valid.append(ev)

    valid.sort(
        key=lambda e: (
            _to_utc(e.source_timestamp),  # type: ignore[arg-type]
            _to_utc(e.exchange_timestamp) if e.exchange_timestamp else _to_utc(e.source_timestamp),  # type: ignore[arg-type]
            e.provider_sequence is None,
            e.provider_sequence if e.provider_sequence is not None else 0,
            e.event_id,
        )
    )
    batch.ordered_events = valid
    return batch
