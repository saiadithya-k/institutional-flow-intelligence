"""SQLAlchemy models for M2.3.7 Leaderboard snapshots, entries, history, and personal isolation."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    Float,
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


class MarketFlowLeaderboardSnapshot(Base):
    """Shared/licensed leaderboard snapshots (never stores PERSONAL_RESTRICTED)."""

    __tablename__ = "market_flow_leaderboard_snapshots"
    __table_args__ = (
        UniqueConstraint("leaderboard_id", "evaluation_cutoff", name="uq_lb_snap_id_cutoff"),
        Index("ix_lb_snap_cat_mkt", "category", "market", "timeframe"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    leaderboard_id: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    top_n: Mapped[int] = mapped_column(Integer, nullable=False)
    evaluation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    total_candidates: Mapped[int] = mapped_column(Integer, nullable=False)
    eligible_candidates: Mapped[int] = mapped_column(Integer, nullable=False)
    excluded_candidates_count: Mapped[int] = mapped_column(Integer, nullable=False)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.7")
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PersonalFlowLeaderboardSnapshot(Base):
    """Isolated personal-research leaderboard snapshots (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_flow_leaderboard_snapshots"
    __table_args__ = (
        UniqueConstraint("leaderboard_id", "evaluation_cutoff", name="uq_p_lb_snap_id_cutoff"),
        Index("ix_p_lb_snap_cat_mkt", "category", "market", "timeframe"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    leaderboard_id: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    top_n: Mapped[int] = mapped_column(Integer, nullable=False)
    evaluation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    total_candidates: Mapped[int] = mapped_column(Integer, nullable=False)
    eligible_candidates: Mapped[int] = mapped_column(Integer, nullable=False)
    excluded_candidates_count: Mapped[int] = mapped_column(Integer, nullable=False)
    calculation_version: Mapped[str] = mapped_column(String(16), nullable=False, default="2.3.7")
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )
    entitlement_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketFlowLeaderboardEntry(Base):
    """Shared/licensed ranked entries linked to a snapshot."""

    __tablename__ = "market_flow_leaderboard_entries"
    __table_args__ = (
        Index("ix_lb_entry_snap_rank", "snapshot_id", "rank"),
        Index("ix_lb_entry_entity", "entity_id", "market"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    snapshot_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    leaderboard_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rank_movement: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ranking_score: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    data_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    component_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)


class PersonalFlowLeaderboardEntry(Base):
    """Isolated personal-research ranked entries (PERSONAL_RESTRICTED only)."""

    __tablename__ = "personal_flow_leaderboard_entries"
    __table_args__ = (
        Index("ix_p_lb_entry_snap_rank", "snapshot_id", "rank"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    snapshot_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    leaderboard_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rank_movement: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ranking_score: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    data_coverage: Mapped[float] = mapped_column(Float, nullable=False)
    component_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    data_classification: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PERSONAL_RESTRICTED"
    )


class MarketFlowLeaderboardHistory(Base):
    """Append-only audit history of leaderboard snapshots."""

    __tablename__ = "market_flow_leaderboard_history"
    __table_args__ = (
        Index("ix_lb_hist_id_time", "leaderboard_id", "recorded_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    snapshot_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    leaderboard_id: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    eligible_candidates: Mapped[int] = mapped_column(Integer, nullable=False)
    data_classification: Mapped[str] = mapped_column(String(32), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
