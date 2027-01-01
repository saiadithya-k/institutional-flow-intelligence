"""What a user saves in the Global Terminal. Each row belongs to one user."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, Float, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class GlobalTerminalLayout(Base):
    """The open panels and the world watchlist of one user."""

    __tablename__ = "global_terminal_layouts"

    owner_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    commands: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    watch: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GlobalPriceAlert(Base):
    """A price the user wants to hear about, inside the app only."""

    __tablename__ = "global_price_alerts"
    __table_args__ = (
        Index("ix_global_price_alerts_owner_time", "owner_user_id", "created_at"),
        Index("ix_global_price_alerts_state", "state"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    owner_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    base: Mapped[float] = mapped_column(Float, nullable=False)
    state: Mapped[str] = mapped_column(String(8), nullable=False, default="ARMED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fired_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
