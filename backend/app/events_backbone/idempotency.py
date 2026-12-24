"""Durable event idempotency service with concurrency protection."""

import asyncio
from typing import Any

from app.core.bounded import put_bounded
from app.events_backbone.enums import EventProcessingState
from app.events_backbone.schemas import EventProcessingRecordSchema

MAX_RECORDS = 50_000


def build_event_idempotency_key(
    *,
    event_id: str,
    consumer_group: str,
    processing_version: str,
    business_id: str | None = None,
) -> str:
    biz = business_id or event_id
    return f"evt:{event_id}:{consumer_group}:{processing_version}:{biz}"


class EventIdempotencyService:
    """Prevents duplicate business effects across redeliveries and concurrent consumers."""

    def __init__(self) -> None:
        self._records: dict[str, EventProcessingRecordSchema] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def get_lock(self, key: str) -> asyncio.Lock:
        if key not in self._locks:
            self._locks[key] = asyncio.Lock()
            if len(self._locks) > MAX_RECORDS:
                # Only drop locks that nobody holds.
                idle = [k for k, lock in self._locks.items() if k != key and not lock.locked()]
                for old in idle[: MAX_RECORDS // 10]:
                    del self._locks[old]
        return self._locks[key]

    def get_completed(self, key: str) -> EventProcessingRecordSchema | None:
        rec = self._records.get(key)
        if rec is not None and rec.state in (
            EventProcessingState.PROCESSED,
            EventProcessingState.ACKNOWLEDGED,
            EventProcessingState.REPLAYED,
        ):
            return rec
        return None

    def get_record(self, key: str) -> EventProcessingRecordSchema | None:
        return self._records.get(key)

    def put_record(self, record: EventProcessingRecordSchema) -> None:
        put_bounded(self._records, record.idempotency_key, record, MAX_RECORDS)

    def list_records(self) -> list[EventProcessingRecordSchema]:
        return list(self._records.values())

    def find_by_event_id(self, event_id: str) -> list[EventProcessingRecordSchema]:
        return [r for r in self._records.values() if r.event_id == event_id]
