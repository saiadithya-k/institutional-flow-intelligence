"""SQLAlchemy models for provider entitlements and entitlement audit history."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, JSON, String, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class ProviderEntitlement(Base):
    """Machine-readable provider entitlement and data access-control record."""

    __tablename__ = "provider_entitlements"
    __table_args__ = (
        Index("ix_provider_entitlements_status_scope", "authorization_status", "access_scope"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    provider_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    entitlement_name: Mapped[str] = mapped_column(String(255), nullable=False)
    access_scope: Mapped[str] = mapped_column(String(32), nullable=False)
    authorization_status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)

    allowed_storage: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_retention: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_internal_analytics: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_ml_training: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_backtesting: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_paper_trading: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_team_display: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_redistribution: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_derived_team_display: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_export: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_commercial_use: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    authorization_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    authorization_document_reference: Mapped[str | None] = mapped_column(String(512), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class EntitlementAuditLog(Base):
    """Immutable audit log of entitlement registrations, updates, revocations, and policy denials."""

    __tablename__ = "entitlement_audit_log"
    __table_args__ = (
        Index("ix_entitlement_audit_provider_created", "provider_code", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    entitlement_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("provider_entitlements.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    new_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False, default="system")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
