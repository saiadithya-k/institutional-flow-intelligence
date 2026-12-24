"""Saves failed events in the database, so they can still be retried after a restart."""

import json
import logging
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.events_backbone.enums import DlqDisposition
from app.events_backbone.models import EventDeadLetter, PersonalEventDeadLetter
from app.events_backbone.schemas import DeadLetterRecordSchema

logger = logging.getLogger(__name__)

TABLES: tuple[type[EventDeadLetter] | type[PersonalEventDeadLetter], ...] = (
    EventDeadLetter,
    PersonalEventDeadLetter,
)
COPIED = (
    "event_id",
    "stream_id",
    "stream_name",
    "consumer_group",
    "event_type",
    "event_version",
    "correlation_id",
    "failure_reason",
    "delivery_attempts",
    "first_failed_at",
    "final_failed_at",
)


def _table_for(record: DeadLetterRecordSchema) -> type[EventDeadLetter] | type[PersonalEventDeadLetter]:
    personal = record.data_classification.value == "PERSONAL_RESTRICTED" or record.stream_name.startswith("ifi:personal:")
    return PersonalEventDeadLetter if personal else EventDeadLetter


def _row(record: DeadLetterRecordSchema) -> dict[str, Any]:
    row: dict[str, Any] = {name: getattr(record, name) for name in COPIED}
    # A failed event can be malformed, so make its text fit the columns.
    for column in _table_for(record).__table__.columns:
        value = row.get(column.name)
        if isinstance(value, str):
            row[column.name] = value.replace("\x00", "")[: getattr(column.type, "length", None)]
    return {
        **row,
        "id": record.dlq_id,
        "failure_category": record.failure_category.value,
        "disposition": record.disposition.value,
        "data_classification": record.data_classification.value,
        "access_scope": record.access_scope.value,
        "original_envelope": json.loads(json.dumps(record.original_envelope, default=str)),
    }


class DeadLetterStore:
    """Writes failed events to the database. What cannot be saved now is tried again later."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.factory = factory
        self.unsaved: dict[UUID, DeadLetterRecordSchema] = {}

    async def save(self, record: DeadLetterRecordSchema) -> None:
        """Insert a failed event, or update what was decided about it."""
        self.unsaved[record.dlq_id] = record
        await self._write(record)

    async def retry_unsaved(self) -> None:
        for record in list(self.unsaved.values()):
            if not await self._write(record):
                return

    async def _write(self, record: DeadLetterRecordSchema) -> bool:
        try:
            stmt = pg_insert(_table_for(record)).values(**_row(record))
            stmt = stmt.on_conflict_do_update(
                index_elements=["id"],
                set_={
                    "disposition": stmt.excluded.disposition,
                    "failure_reason": stmt.excluded.failure_reason,
                },
            )
            async with self.factory() as session:
                await session.execute(stmt)
                await session.commit()
        except Exception as exc:
            logger.warning("Failed event %s is not saved yet: %s", record.event_id, exc)
            return False
        if self.unsaved.get(record.dlq_id) is record:
            del self.unsaved[record.dlq_id]
        return True

    async def forget(self, record: DeadLetterRecordSchema) -> None:
        """Delete an event that no longer fits in the list, so the table cannot grow without limit."""
        self.unsaved.pop(record.dlq_id, None)
        try:
            async with self.factory() as session:
                await session.execute(delete(_table_for(record)).where(_table_for(record).id == record.dlq_id))
                await session.commit()
        except Exception as exc:
            logger.warning("Failed event %s was not deleted: %s", record.event_id, exc)

    async def load(self, limit: int) -> list[DeadLetterRecordSchema]:
        """The newest events that still need a decision, oldest first."""
        found: list[DeadLetterRecordSchema] = []
        async with self.factory() as session:
            for table in TABLES:
                rows = await session.scalars(
                    select(table)
                    .where(table.disposition == DlqDisposition.PENDING_REVIEW.value)
                    .order_by(table.final_failed_at.desc())
                    .limit(limit)
                )
                for row in rows:
                    envelope = row.original_envelope or {}
                    found.append(
                        DeadLetterRecordSchema(
                            **{name: getattr(row, name) for name in COPIED},
                            dlq_id=row.id,
                            causation_id=envelope.get("causation_id") or None,
                            provider_code=envelope.get("provider_code") or None,
                            failure_category=row.failure_category,
                            disposition=row.disposition,
                            data_classification=row.data_classification,
                            access_scope=row.access_scope,
                            original_envelope=envelope,
                        )
                    )
        found.sort(key=lambda r: r.final_failed_at)
        return found[-limit:]
