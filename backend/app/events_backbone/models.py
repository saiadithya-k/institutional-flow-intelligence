"""SQLAlchemy models for M2.4.2 event processing, delivery attempts, DLQ, replay, and personal isolation."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class EventProcessingRecord(Base):
    """Durable shared event processing & idempotency record."""

    __tablename__ = "event_processing_records"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_evt_proc_idem"),
        Index("ix_evt_proc_eid_grp", "event_id", "consumer_group"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    stream_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    consumer_group: Mapped[str] = mapped_column(String(64), nullable=False)
    consumer_name: Mapped[str] = mapped_column(String(64), nullable=False)
    processing_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.4.2")
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    delivery_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    error_class: Mapped[str | None] = mapped_column(String(24), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalEventProcessingRecord(Base):
    """Isolated personal event processing record (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_event_processing_records"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_p_evt_proc_idem"),
        Index("ix_p_evt_proc_eid_grp", "event_id", "consumer_group"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    stream_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    consumer_group: Mapped[str] = mapped_column(String(64), nullable=False)
    consumer_name: Mapped[str] = mapped_column(String(64), nullable=False)
    processing_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.4.2")
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    delivery_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    error_class: Mapped[str | None] = mapped_column(String(24), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="PERSONAL")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EventDeliveryAttempt(Base):
    """Audit log of individual event delivery attempts."""

    __tablename__ = "event_delivery_attempts"
    __table_args__ = (Index("ix_evt_deliv_eid", "event_id", "attempted_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    consumer_group: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    error_class: Mapped[str | None] = mapped_column(String(24), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EventDeadLetter(Base):
    """Durable shared dead-letter queue table."""

    __tablename__ = "event_dead_letters"
    __table_args__ = (Index("ix_evt_dlq_disp_stream", "disposition", "stream_name"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    stream_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    consumer_group: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    event_version: Mapped[str] = mapped_column(String(16), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    failure_category: Mapped[str] = mapped_column(String(24), nullable=False)
    failure_reason: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    disposition: Mapped[str] = mapped_column(String(24), nullable=False)
    original_envelope: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False)
    first_failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    final_failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PersonalEventDeadLetter(Base):
    """Isolated personal dead-letter queue table (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_event_dead_letters"
    __table_args__ = (Index("ix_p_evt_dlq_disp_stream", "disposition", "stream_name"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    stream_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    consumer_group: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    event_version: Mapped[str] = mapped_column(String(16), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    failure_category: Mapped[str] = mapped_column(String(24), nullable=False)
    failure_reason: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    disposition: Mapped[str] = mapped_column(String(24), nullable=False)
    original_envelope: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    access_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="PERSONAL")
    first_failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    final_failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EventReplayHistory(Base):
    """Audit trail of controlled DLQ replays."""

    __tablename__ = "event_replay_history"
    __table_args__ = (Index("ix_evt_replay_dlq", "dlq_id", "replayed_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    dlq_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    original_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    permitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    outcome: Mapped[str] = mapped_column(String(48), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    replayed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ConsumerGroupRegistry(Base):
    """Registered Redis Streams consumer groups and last-active metadata."""

    __tablename__ = "consumer_group_registry"
    __table_args__ = (
        UniqueConstraint("stream_name", "group_name", "consumer_name", name="uq_cg_reg_key"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    group_name: Mapped[str] = mapped_column(String(64), nullable=False)
    consumer_name: Mapped[str] = mapped_column(String(64), nullable=False)
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
