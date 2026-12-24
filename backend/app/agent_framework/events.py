"""Versioned event contracts for Redis Streams-based agent communication."""

from datetime import datetime, timezone
from enum import Enum
import json
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class EventType(str, Enum):
    """Canonical event types exchanged over Redis Streams."""

    MARKET_TRADE_RECEIVED = "market.trade.received"
    MARKET_DATA_VALIDATED = "market.data.validated"
    MARKET_DATA_REJECTED = "market.data.rejected"
    MARKET_PROVIDER_DISCONNECTED = "market.provider.disconnected"
    MARKET_PROVIDER_RECONNECTED = "market.provider.reconnected"
    INSTITUTIONAL_SIGNAL_GENERATED = "institutional.signal.generated"
    RANKING_UPDATED = "ranking.updated"
    AGENT_HEALTH_CHANGED = "agent.health.changed"
    AGENT_ERROR_DETECTED = "agent.error.detected"
    AGENT_RECOVERY_COMPLETED = "agent.recovery.completed"
    INSTRUMENT_DISCOVERED = "instrument.discovered"
    INSTRUMENT_UPDATED = "instrument.updated"
    INSTRUMENT_DISCOVERY_COMPLETED = "instrument.discovery.completed"
    INSTRUMENT_DISCOVERY_FAILED = "instrument.discovery.failed"
    FX_RATE_RECEIVED = "fx.rate.received"
    FX_RATE_VALIDATED = "fx.rate.validated"
    FX_RATE_REJECTED = "fx.rate.rejected"
    FX_SYNC_STARTED = "fx.sync.started"
    FX_SYNC_COMPLETED = "fx.sync.completed"
    FX_SYNC_FAILED = "fx.sync.failed"
    MACRO_SERIES_DISCOVERED = "macro.series.discovered"
    MACRO_OBSERVATION_RECEIVED = "macro.observation.received"
    MACRO_OBSERVATION_UPDATED = "macro.observation.updated"
    MACRO_OBSERVATION_REVISED = "macro.observation.revised"
    MACRO_OBSERVATION_REJECTED = "macro.observation.rejected"
    MACRO_SYNC_STARTED = "macro.sync.started"
    MACRO_SYNC_COMPLETED = "macro.sync.completed"
    MACRO_SYNC_FAILED = "macro.sync.failed"
    SEC_COMPANY_DISCOVERED = "sec.company.discovered"
    SEC_FILING_DISCOVERED = "sec.filing.discovered"
    SEC_FILING_INGESTED = "sec.filing.ingested"
    SEC_FILING_UPDATED = "sec.filing.updated"
    SEC_XBRL_FACT_RECEIVED = "sec.xbrl.fact.received"
    SEC_OWNERSHIP_DISCLOSED = "sec.ownership.disclosed"
    SEC_13F_HOLDING_RECEIVED = "sec.13f.holding.received"
    SEC_INSIDER_TRANSACTION_RECEIVED = "sec.insider.transaction.received"
    SEC_EXTRACTION_FAILED = "sec.extraction.failed"
    SEC_SYNC_COMPLETED = "sec.sync.completed"
    SEC_SYNC_FAILED = "sec.sync.failed"
    MARKET_DATA_TWELVE_DATA_RECEIVED = "market_data.twelve_data.received"
    MARKET_DATA_TWELVE_DATA_FAILED = "market_data.twelve_data.failed"
    MARKET_DATA_ALPACA_RECEIVED = "market_data.alpaca.received"
    MARKET_DATA_ALPACA_FAILED = "market_data.alpaca.failed"
    MARKET_DATA_PROVIDER_ENTITLEMENT_CHANGED = "market_data.provider.entitlement_changed"
    MARKET_DATA_PROVIDER_RATE_LIMITED = "market_data.provider.rate_limited"
    PERSONAL_UPSTOX_FEED_RECEIVED = "personal.upstox.feed.received"
    PERSONAL_UPSTOX_CANDLE_INGESTED = "personal.upstox.candle.ingested"
    PERSONAL_UPSTOX_QUALITY_ALERT = "personal.upstox.quality.alert"
    PERSONAL_UPSTOX_FAILED = "personal.upstox.failed"
    MARKET_FLOW_TRADE_CLASSIFIED = "market_flow.trade_classified.v1"
    PERSONAL_MARKET_FLOW_TRADE_CLASSIFIED = "personal.market_flow.trade_classified.v1"
    MARKET_FLOW_AGGREGATE_UPDATED = "market_flow.aggregate_updated.v1"
    PERSONAL_MARKET_FLOW_AGGREGATE_UPDATED = "personal.market_flow.aggregate_updated.v1"
    MARKET_FLOW_CVD_UPDATED = "market_flow.cvd_updated.v1"
    PERSONAL_MARKET_FLOW_CVD_UPDATED = "personal.market_flow.cvd_updated.v1"
    MARKET_FLOW_VOLUME_SURGE_DETECTED = "market_flow.volume_surge_detected.v1"
    PERSONAL_MARKET_FLOW_VOLUME_SURGE_DETECTED = "personal.market_flow.volume_surge_detected.v1"
    INSTITUTIONAL_CANDIDATE_DETECTED = "institutional_activity.candidate_detected.v1"
    PERSONAL_INSTITUTIONAL_CANDIDATE_DETECTED = "personal.institutional_activity.candidate_detected.v1"
    INSTITUTIONAL_CANDIDATE_UPDATED = "institutional_activity.candidate_updated.v1"
    PERSONAL_INSTITUTIONAL_CANDIDATE_UPDATED = "personal.institutional_activity.candidate_updated.v1"
    INSTITUTIONAL_CANDIDATE_RESOLVED = "institutional_activity.candidate_resolved.v1"
    PERSONAL_INSTITUTIONAL_CANDIDATE_RESOLVED = "personal.institutional_activity.candidate_resolved.v1"
    INSTITUTIONAL_EVIDENCE_RECORDED = "institutional_activity.evidence_recorded.v1"
    PERSONAL_INSTITUTIONAL_EVIDENCE_RECORDED = "personal.institutional_activity.evidence_recorded.v1"
    MARKET_FLOW_STRENGTH_SCORE_UPDATED = "market_flow.strength_score_updated.v1"
    PERSONAL_MARKET_FLOW_STRENGTH_SCORE_UPDATED = "personal.market_flow.strength_score_updated.v1"
    MARKET_FLOW_ACTIVITY_INTENSITY_UPDATED = "market_flow.activity_intensity_updated.v1"
    PERSONAL_MARKET_FLOW_ACTIVITY_INTENSITY_UPDATED = "personal.market_flow.activity_intensity_updated.v1"
    MARKET_FLOW_SCORE_INVALIDATED = "market_flow.score_invalidated.v1"
    PERSONAL_MARKET_FLOW_SCORE_INVALIDATED = "personal.market_flow.score_invalidated.v1"
    MARKET_FLOW_CONFIRMATION_UPDATED = "market_flow.confirmation_updated.v1"
    PERSONAL_MARKET_FLOW_CONFIRMATION_UPDATED = "personal.market_flow.confirmation_updated.v1"
    MARKET_FLOW_CONFIRMATION_CONFLICTED = "market_flow.confirmation_conflicted.v1"
    PERSONAL_MARKET_FLOW_CONFIRMATION_CONFLICTED = "personal.market_flow.confirmation_conflicted.v1"
    MARKET_FLOW_CONFIRMATION_INVALIDATED = "market_flow.confirmation_invalidated.v1"
    PERSONAL_MARKET_FLOW_CONFIRMATION_INVALIDATED = "personal.market_flow.confirmation_invalidated.v1"
    MARKET_FLOW_CONFIRMATION_EXPIRED = "market_flow.confirmation_expired.v1"
    PERSONAL_MARKET_FLOW_CONFIRMATION_EXPIRED = "personal.market_flow.confirmation_expired.v1"
    MARKET_FLOW_SECTOR_AGGREGATION_UPDATED = "market_flow.sector_aggregation_updated.v1"
    PERSONAL_MARKET_FLOW_SECTOR_AGGREGATION_UPDATED = "personal.market_flow.sector_aggregation_updated.v1"
    MARKET_FLOW_MARKET_AGGREGATION_UPDATED = "market_flow.market_aggregation_updated.v1"
    PERSONAL_MARKET_FLOW_MARKET_AGGREGATION_UPDATED = "personal.market_flow.market_aggregation_updated.v1"
    MARKET_FLOW_AGGREGATION_DEGRADED = "market_flow.aggregation_degraded.v1"
    PERSONAL_MARKET_FLOW_AGGREGATION_DEGRADED = "personal.market_flow.aggregation_degraded.v1"
    MARKET_FLOW_AGGREGATION_INVALIDATED = "market_flow.aggregation_invalidated.v1"
    PERSONAL_MARKET_FLOW_AGGREGATION_INVALIDATED = "personal.market_flow.aggregation_invalidated.v1"
    MARKET_FLOW_LEADERBOARD_UPDATED = "market_flow.leaderboard_updated.v1"
    PERSONAL_MARKET_FLOW_LEADERBOARD_UPDATED = "personal.market_flow.leaderboard_updated.v1"
    MARKET_FLOW_LEADERBOARD_ENTRY_ENTERED = "market_flow.leaderboard_entry_entered.v1"
    PERSONAL_MARKET_FLOW_LEADERBOARD_ENTRY_ENTERED = "personal.market_flow.leaderboard_entry_entered.v1"
    MARKET_FLOW_LEADERBOARD_ENTRY_EXITED = "market_flow.leaderboard_entry_exited.v1"
    PERSONAL_MARKET_FLOW_LEADERBOARD_ENTRY_EXITED = "personal.market_flow.leaderboard_entry_exited.v1"
    MARKET_FLOW_LEADERBOARD_RANK_CHANGED = "market_flow.leaderboard_rank_changed.v1"
    PERSONAL_MARKET_FLOW_LEADERBOARD_RANK_CHANGED = "personal.market_flow.leaderboard_rank_changed.v1"
    MARKET_FLOW_LEADERBOARD_DEGRADED = "market_flow.leaderboard_degraded.v1"
    PERSONAL_MARKET_FLOW_LEADERBOARD_DEGRADED = "personal.market_flow.leaderboard_degraded.v1"
    MARKET_FLOW_SIGNAL_DETECTED = "market_flow.signal_detected.v1"
    PERSONAL_MARKET_FLOW_SIGNAL_DETECTED = "personal.market_flow.signal_detected.v1"
    MARKET_FLOW_SIGNAL_UPDATED = "market_flow.signal_updated.v1"
    PERSONAL_MARKET_FLOW_SIGNAL_UPDATED = "personal.market_flow.signal_updated.v1"
    MARKET_FLOW_SIGNAL_ESCALATED = "market_flow.signal_escalated.v1"
    PERSONAL_MARKET_FLOW_SIGNAL_ESCALATED = "personal.market_flow.signal_escalated.v1"
    MARKET_FLOW_SIGNAL_ACKNOWLEDGED = "market_flow.signal_acknowledged.v1"
    PERSONAL_MARKET_FLOW_SIGNAL_ACKNOWLEDGED = "personal.market_flow.signal_acknowledged.v1"
    MARKET_FLOW_SIGNAL_RESOLVED = "market_flow.signal_resolved.v1"
    PERSONAL_MARKET_FLOW_SIGNAL_RESOLVED = "personal.market_flow.signal_resolved.v1"
    MARKET_FLOW_SIGNAL_INVALIDATED = "market_flow.signal_invalidated.v1"
    PERSONAL_MARKET_FLOW_SIGNAL_INVALIDATED = "personal.market_flow.signal_invalidated.v1"
    MARKET_FLOW_SIGNAL_EXPIRED = "market_flow.signal_expired.v1"
    PERSONAL_MARKET_FLOW_SIGNAL_EXPIRED = "personal.market_flow.signal_expired.v1"
    MARKET_FLOW_PIPELINE_STARTED = "market_flow.pipeline_started.v1"
    PERSONAL_MARKET_FLOW_PIPELINE_STARTED = "personal.market_flow.pipeline_started.v1"
    MARKET_FLOW_PIPELINE_STAGE_STARTED = "market_flow.pipeline_stage_started.v1"
    PERSONAL_MARKET_FLOW_PIPELINE_STAGE_STARTED = "personal.market_flow.pipeline_stage_started.v1"
    MARKET_FLOW_PIPELINE_STAGE_COMPLETED = "market_flow.pipeline_stage_completed.v1"
    PERSONAL_MARKET_FLOW_PIPELINE_STAGE_COMPLETED = "personal.market_flow.pipeline_stage_completed.v1"
    MARKET_FLOW_PIPELINE_STAGE_FAILED = "market_flow.pipeline_stage_failed.v1"
    PERSONAL_MARKET_FLOW_PIPELINE_STAGE_FAILED = "personal.market_flow.pipeline_stage_failed.v1"
    MARKET_FLOW_PIPELINE_COMPLETED = "market_flow.pipeline_completed.v1"
    PERSONAL_MARKET_FLOW_PIPELINE_COMPLETED = "personal.market_flow.pipeline_completed.v1"
    MARKET_FLOW_PIPELINE_FAILED = "market_flow.pipeline_failed.v1"
    PERSONAL_MARKET_FLOW_PIPELINE_FAILED = "personal.market_flow.pipeline_failed.v1"
    MARKET_FLOW_WINDOW_OPENED = "market_flow.window_opened.v1"
    PERSONAL_MARKET_FLOW_WINDOW_OPENED = "personal.market_flow.window_opened.v1"
    MARKET_FLOW_WINDOW_UPDATED = "market_flow.window_updated.v1"
    PERSONAL_MARKET_FLOW_WINDOW_UPDATED = "personal.market_flow.window_updated.v1"
    MARKET_FLOW_WINDOW_CLOSED = "market_flow.window_closed.v1"
    PERSONAL_MARKET_FLOW_WINDOW_CLOSED = "personal.market_flow.window_closed.v1"
    MARKET_FLOW_WINDOW_FINALIZED = "market_flow.window_finalized.v1"
    PERSONAL_MARKET_FLOW_WINDOW_FINALIZED = "personal.market_flow.window_finalized.v1"
    MARKET_FLOW_WINDOW_REBUILD_REQUESTED = "market_flow.window_rebuild_requested.v1"
    PERSONAL_MARKET_FLOW_WINDOW_REBUILD_REQUESTED = "personal.market_flow.window_rebuild_requested.v1"
    MARKET_FLOW_WINDOW_REBUILT = "market_flow.window_rebuilt.v1"
    PERSONAL_MARKET_FLOW_WINDOW_REBUILT = "personal.market_flow.window_rebuilt.v1"
    MARKET_FLOW_SCHEDULER_DEGRADED = "market_flow.scheduler_degraded.v1"
    PERSONAL_MARKET_FLOW_SCHEDULER_DEGRADED = "personal.market_flow.scheduler_degraded.v1"
    MARKET_FLOW_REPLAY_STARTED = "market_flow.replay_started.v1"
    PERSONAL_MARKET_FLOW_REPLAY_STARTED = "personal.market_flow.replay_started.v1"
    MARKET_FLOW_REPLAY_CHECKPOINTED = "market_flow.replay_checkpointed.v1"
    PERSONAL_MARKET_FLOW_REPLAY_CHECKPOINTED = "personal.market_flow.replay_checkpointed.v1"
    MARKET_FLOW_REPLAY_PAUSED = "market_flow.replay_paused.v1"
    PERSONAL_MARKET_FLOW_REPLAY_PAUSED = "personal.market_flow.replay_paused.v1"
    MARKET_FLOW_REPLAY_RESUMED = "market_flow.replay_resumed.v1"
    PERSONAL_MARKET_FLOW_REPLAY_RESUMED = "personal.market_flow.replay_resumed.v1"
    MARKET_FLOW_REPLAY_COMPLETED = "market_flow.replay_completed.v1"
    PERSONAL_MARKET_FLOW_REPLAY_COMPLETED = "personal.market_flow.replay_completed.v1"
    MARKET_FLOW_REPLAY_FAILED = "market_flow.replay_failed.v1"
    PERSONAL_MARKET_FLOW_REPLAY_FAILED = "personal.market_flow.replay_failed.v1"
    MARKET_FLOW_REPLAY_CANCELLED = "market_flow.replay_cancelled.v1"
    PERSONAL_MARKET_FLOW_REPLAY_CANCELLED = "personal.market_flow.replay_cancelled.v1"
    MARKET_FLOW_REBUILD_REQUESTED = "market_flow.rebuild_requested.v1"
    PERSONAL_MARKET_FLOW_REBUILD_REQUESTED = "personal.market_flow.rebuild_requested.v1"
    MARKET_FLOW_REBUILD_COMPLETED = "market_flow.rebuild_completed.v1"
    PERSONAL_MARKET_FLOW_REBUILD_COMPLETED = "personal.market_flow.rebuild_completed.v1"
    FUNDAMENTAL_FILING_RECEIVED = "fundamental.filing.received"
    FUNDAMENTAL_FINANCIALS_UPDATED = "fundamental.financials.updated"
    FUNDAMENTAL_SHAREHOLDING_UPDATED = "fundamental.shareholding.updated"
    FUNDAMENTAL_MATERIAL_EVENT_DETECTED = "fundamental.material_event.detected"
    FUNDAMENTAL_METRICS_CALCULATED = "fundamental.metrics.calculated"
    FUNDAMENTAL_ANOMALY_DETECTED = "fundamental.anomaly.detected"
    FUNDAMENTAL_DOCUMENT_RECEIVED = "fundamental.document.received"
    FUNDAMENTAL_DOCUMENT_EXTRACTED = "fundamental.document.extracted"
    FUNDAMENTAL_EVIDENCE_VERIFIED = "fundamental.evidence.verified"
    FUNDAMENTAL_EVIDENCE_DISPUTED = "fundamental.evidence.disputed"
    FUNDAMENTAL_EVIDENCE_FAILED = "fundamental.evidence.failed"
    AGENT_EXECUTION_STARTED = "agent.execution.started.v1"
    AGENT_EXECUTION_COMPLETED = "agent.execution.completed.v1"
    AGENT_EXECUTION_FAILED = "agent.execution.failed.v1"
    MARKET_DATA_QUALITY_WARNING = "market_data.quality.warning.v1"
    INSTITUTIONAL_FLOW_UPDATED = "institutional.flow.updated.v1"
    INSTITUTIONAL_ACCUM_DIST_DETECTED = "institutional.accumulation_distribution.detected.v1"
    RISK_EVALUATION_COMPLETED = "risk.evaluation.completed.v1"
    RISK_LIMIT_BREACHED = "risk.limit.breached.v1"
    PAPER_ORDER_CREATED = "paper.order.created.v1"
    PAPER_ORDER_APPROVED = "paper.order.approved.v1"
    PAPER_ORDER_REJECTED = "paper.order.rejected.v1"
    PAPER_ORDER_FILLED = "paper.order.filled.v1"
    PAPER_ORDER_CANCELLED = "paper.order.cancelled.v1"
    PAPER_POSITION_UPDATED = "paper.position.updated.v1"
    PAPER_PORTFOLIO_UPDATED = "paper.portfolio.updated.v1"
    BACKTEST_RUN_STARTED = "backtest.run.started.v1"
    BACKTEST_RUN_COMPLETED = "backtest.run.completed.v1"
    BACKTEST_RUN_FAILED = "backtest.run.failed.v1"
    SURVEILLANCE_CYCLE_COMPLETED = "surveillance.cycle.completed.v1"
    SURVEILLANCE_ALERT_GENERATED = "surveillance.alert.generated.v1"
    SURVEILLANCE_ALERT_RESOLVED = "surveillance.alert.resolved.v1"
    SURVEILLANCE_ALERT_ACKNOWLEDGED = "surveillance.alert.acknowledged.v1"
    SURVEILLANCE_ALERT_DISMISSED = "surveillance.alert.dismissed.v1"
    PERSONAL_SURVEILLANCE_ALERT_GENERATED = "personal.surveillance.alert.generated.v1"
    PERSONAL_SURVEILLANCE_ALERT_RESOLVED = "personal.surveillance.alert.resolved.v1"


STREAM_NAMES: dict[EventType, str] = {
    EventType.MARKET_TRADE_RECEIVED: "ifi:stream:market.raw",
    EventType.MARKET_DATA_VALIDATED: "ifi:stream:market.validated",
    EventType.MARKET_DATA_REJECTED: "ifi:stream:market.rejected",
    EventType.MARKET_PROVIDER_DISCONNECTED: "ifi:stream:provider.status",
    EventType.MARKET_PROVIDER_RECONNECTED: "ifi:stream:provider.status",
    EventType.INSTITUTIONAL_SIGNAL_GENERATED: "ifi:stream:signals.institutional",
    EventType.RANKING_UPDATED: "ifi:stream:rankings",
    EventType.AGENT_HEALTH_CHANGED: "ifi:stream:agent.health",
    EventType.AGENT_ERROR_DETECTED: "ifi:stream:agent.errors",
    EventType.AGENT_RECOVERY_COMPLETED: "ifi:stream:agent.recovery",
    EventType.INSTRUMENT_DISCOVERED: "ifi:stream:instruments.discovery",
    EventType.INSTRUMENT_UPDATED: "ifi:stream:instruments.discovery",
    EventType.INSTRUMENT_DISCOVERY_COMPLETED: "ifi:stream:instruments.discovery",
    EventType.INSTRUMENT_DISCOVERY_FAILED: "ifi:stream:instruments.discovery",
    EventType.FX_RATE_RECEIVED: "ifi:stream:fx.rates",
    EventType.FX_RATE_VALIDATED: "ifi:stream:fx.rates",
    EventType.FX_RATE_REJECTED: "ifi:stream:fx.rates",
    EventType.FX_SYNC_STARTED: "ifi:stream:fx.sync",
    EventType.FX_SYNC_COMPLETED: "ifi:stream:fx.sync",
    EventType.FX_SYNC_FAILED: "ifi:stream:fx.sync",
    EventType.MACRO_SERIES_DISCOVERED: "ifi:stream:macro.series",
    EventType.MACRO_OBSERVATION_RECEIVED: "ifi:stream:macro.observations",
    EventType.MACRO_OBSERVATION_UPDATED: "ifi:stream:macro.observations",
    EventType.MACRO_OBSERVATION_REVISED: "ifi:stream:macro.observations",
    EventType.MACRO_OBSERVATION_REJECTED: "ifi:stream:macro.observations",
    EventType.MACRO_SYNC_STARTED: "ifi:stream:macro.sync",
    EventType.MACRO_SYNC_COMPLETED: "ifi:stream:macro.sync",
    EventType.MACRO_SYNC_FAILED: "ifi:stream:macro.sync",
    EventType.SEC_COMPANY_DISCOVERED: "ifi:stream:sec.companies",
    EventType.SEC_FILING_DISCOVERED: "ifi:stream:sec.filings",
    EventType.SEC_FILING_INGESTED: "ifi:stream:sec.filings",
    EventType.SEC_FILING_UPDATED: "ifi:stream:sec.filings",
    EventType.SEC_XBRL_FACT_RECEIVED: "ifi:stream:sec.xbrl",
    EventType.SEC_OWNERSHIP_DISCLOSED: "ifi:stream:sec.ownership",
    EventType.SEC_13F_HOLDING_RECEIVED: "ifi:stream:sec.ownership",
    EventType.SEC_INSIDER_TRANSACTION_RECEIVED: "ifi:stream:sec.insider",
    EventType.SEC_EXTRACTION_FAILED: "ifi:stream:sec.errors",
    EventType.SEC_SYNC_COMPLETED: "ifi:stream:sec.sync",
    EventType.SEC_SYNC_FAILED: "ifi:stream:sec.sync",
    EventType.MARKET_DATA_TWELVE_DATA_RECEIVED: "ifi:stream:market_data.twelve_data",
    EventType.MARKET_DATA_TWELVE_DATA_FAILED: "ifi:stream:market_data.twelve_data",
    EventType.MARKET_DATA_ALPACA_RECEIVED: "ifi:stream:market_data.alpaca",
    EventType.MARKET_DATA_ALPACA_FAILED: "ifi:stream:market_data.alpaca",
    EventType.MARKET_DATA_PROVIDER_ENTITLEMENT_CHANGED: "ifi:stream:provider.status",
    EventType.MARKET_DATA_PROVIDER_RATE_LIMITED: "ifi:stream:provider.status",
    EventType.PERSONAL_UPSTOX_FEED_RECEIVED: "ifi:personal:upstox.feed",
    EventType.PERSONAL_UPSTOX_CANDLE_INGESTED: "ifi:personal:upstox.candles",
    EventType.PERSONAL_UPSTOX_QUALITY_ALERT: "ifi:personal:upstox.quality",
    EventType.PERSONAL_UPSTOX_FAILED: "ifi:personal:upstox.errors",
    EventType.MARKET_FLOW_TRADE_CLASSIFIED: "ifi:stream:market_flow.classified",
    EventType.PERSONAL_MARKET_FLOW_TRADE_CLASSIFIED: "ifi:personal:market_flow.classified",
    EventType.MARKET_FLOW_AGGREGATE_UPDATED: "ifi:stream:market_flow.aggregates",
    EventType.PERSONAL_MARKET_FLOW_AGGREGATE_UPDATED: "ifi:personal:market_flow.aggregates",
    EventType.MARKET_FLOW_CVD_UPDATED: "ifi:stream:market_flow.cvd",
    EventType.PERSONAL_MARKET_FLOW_CVD_UPDATED: "ifi:personal:market_flow.cvd",
    EventType.MARKET_FLOW_VOLUME_SURGE_DETECTED: "ifi:stream:market_flow.surge",
    EventType.PERSONAL_MARKET_FLOW_VOLUME_SURGE_DETECTED: "ifi:personal:market_flow.surge",
    EventType.INSTITUTIONAL_CANDIDATE_DETECTED: "ifi:stream:institutional.candidates",
    EventType.PERSONAL_INSTITUTIONAL_CANDIDATE_DETECTED: "ifi:personal:institutional.candidates",
    EventType.INSTITUTIONAL_CANDIDATE_UPDATED: "ifi:stream:institutional.candidates",
    EventType.PERSONAL_INSTITUTIONAL_CANDIDATE_UPDATED: "ifi:personal:institutional.candidates",
    EventType.INSTITUTIONAL_CANDIDATE_RESOLVED: "ifi:stream:institutional.candidates",
    EventType.PERSONAL_INSTITUTIONAL_CANDIDATE_RESOLVED: "ifi:personal:institutional.candidates",
    EventType.INSTITUTIONAL_EVIDENCE_RECORDED: "ifi:stream:institutional.evidence",
    EventType.PERSONAL_INSTITUTIONAL_EVIDENCE_RECORDED: "ifi:personal:institutional.evidence",
    EventType.MARKET_FLOW_STRENGTH_SCORE_UPDATED: "ifi:stream:market_flow.strength",
    EventType.PERSONAL_MARKET_FLOW_STRENGTH_SCORE_UPDATED: "ifi:personal:market_flow.strength",
    EventType.MARKET_FLOW_ACTIVITY_INTENSITY_UPDATED: "ifi:stream:market_flow.intensity",
    EventType.PERSONAL_MARKET_FLOW_ACTIVITY_INTENSITY_UPDATED: "ifi:personal:market_flow.intensity",
    EventType.MARKET_FLOW_SCORE_INVALIDATED: "ifi:stream:market_flow.strength",
    EventType.PERSONAL_MARKET_FLOW_SCORE_INVALIDATED: "ifi:personal:market_flow.strength",
    EventType.MARKET_FLOW_CONFIRMATION_UPDATED: "ifi:stream:market_flow.confirmation",
    EventType.PERSONAL_MARKET_FLOW_CONFIRMATION_UPDATED: "ifi:personal:market_flow.confirmation",
    EventType.MARKET_FLOW_CONFIRMATION_CONFLICTED: "ifi:stream:market_flow.confirmation",
    EventType.PERSONAL_MARKET_FLOW_CONFIRMATION_CONFLICTED: "ifi:personal:market_flow.confirmation",
    EventType.MARKET_FLOW_CONFIRMATION_INVALIDATED: "ifi:stream:market_flow.confirmation",
    EventType.PERSONAL_MARKET_FLOW_CONFIRMATION_INVALIDATED: "ifi:personal:market_flow.confirmation",
    EventType.MARKET_FLOW_CONFIRMATION_EXPIRED: "ifi:stream:market_flow.confirmation",
    EventType.PERSONAL_MARKET_FLOW_CONFIRMATION_EXPIRED: "ifi:personal:market_flow.confirmation",
    EventType.MARKET_FLOW_SECTOR_AGGREGATION_UPDATED: "ifi:stream:market_flow.aggregation",
    EventType.PERSONAL_MARKET_FLOW_SECTOR_AGGREGATION_UPDATED: "ifi:personal:market_flow.aggregation",
    EventType.MARKET_FLOW_MARKET_AGGREGATION_UPDATED: "ifi:stream:market_flow.aggregation",
    EventType.PERSONAL_MARKET_FLOW_MARKET_AGGREGATION_UPDATED: "ifi:personal:market_flow.aggregation",
    EventType.MARKET_FLOW_AGGREGATION_DEGRADED: "ifi:stream:market_flow.aggregation",
    EventType.PERSONAL_MARKET_FLOW_AGGREGATION_DEGRADED: "ifi:personal:market_flow.aggregation",
    EventType.MARKET_FLOW_AGGREGATION_INVALIDATED: "ifi:stream:market_flow.aggregation",
    EventType.PERSONAL_MARKET_FLOW_AGGREGATION_INVALIDATED: "ifi:personal:market_flow.aggregation",
    EventType.MARKET_FLOW_LEADERBOARD_UPDATED: "ifi:stream:market_flow.leaderboards",
    EventType.PERSONAL_MARKET_FLOW_LEADERBOARD_UPDATED: "ifi:personal:market_flow.leaderboards",
    EventType.MARKET_FLOW_LEADERBOARD_ENTRY_ENTERED: "ifi:stream:market_flow.leaderboards",
    EventType.PERSONAL_MARKET_FLOW_LEADERBOARD_ENTRY_ENTERED: "ifi:personal:market_flow.leaderboards",
    EventType.MARKET_FLOW_LEADERBOARD_ENTRY_EXITED: "ifi:stream:market_flow.leaderboards",
    EventType.PERSONAL_MARKET_FLOW_LEADERBOARD_ENTRY_EXITED: "ifi:personal:market_flow.leaderboards",
    EventType.MARKET_FLOW_LEADERBOARD_RANK_CHANGED: "ifi:stream:market_flow.leaderboards",
    EventType.PERSONAL_MARKET_FLOW_LEADERBOARD_RANK_CHANGED: "ifi:personal:market_flow.leaderboards",
    EventType.MARKET_FLOW_LEADERBOARD_DEGRADED: "ifi:stream:market_flow.leaderboards",
    EventType.PERSONAL_MARKET_FLOW_LEADERBOARD_DEGRADED: "ifi:personal:market_flow.leaderboards",
    EventType.MARKET_FLOW_SIGNAL_DETECTED: "ifi:stream:market_flow.signals",
    EventType.PERSONAL_MARKET_FLOW_SIGNAL_DETECTED: "ifi:personal:market_flow.signals",
    EventType.MARKET_FLOW_SIGNAL_UPDATED: "ifi:stream:market_flow.signals",
    EventType.PERSONAL_MARKET_FLOW_SIGNAL_UPDATED: "ifi:personal:market_flow.signals",
    EventType.MARKET_FLOW_SIGNAL_ESCALATED: "ifi:stream:market_flow.signals",
    EventType.PERSONAL_MARKET_FLOW_SIGNAL_ESCALATED: "ifi:personal:market_flow.signals",
    EventType.MARKET_FLOW_SIGNAL_ACKNOWLEDGED: "ifi:stream:market_flow.signals",
    EventType.PERSONAL_MARKET_FLOW_SIGNAL_ACKNOWLEDGED: "ifi:personal:market_flow.signals",
    EventType.MARKET_FLOW_SIGNAL_RESOLVED: "ifi:stream:market_flow.signals",
    EventType.PERSONAL_MARKET_FLOW_SIGNAL_RESOLVED: "ifi:personal:market_flow.signals",
    EventType.MARKET_FLOW_SIGNAL_INVALIDATED: "ifi:stream:market_flow.signals",
    EventType.PERSONAL_MARKET_FLOW_SIGNAL_INVALIDATED: "ifi:personal:market_flow.signals",
    EventType.MARKET_FLOW_SIGNAL_EXPIRED: "ifi:stream:market_flow.signals",
    EventType.PERSONAL_MARKET_FLOW_SIGNAL_EXPIRED: "ifi:personal:market_flow.signals",
    EventType.MARKET_FLOW_PIPELINE_STARTED: "ifi:stream:market_flow.orchestration",
    EventType.PERSONAL_MARKET_FLOW_PIPELINE_STARTED: "ifi:personal:market_flow.orchestration",
    EventType.MARKET_FLOW_PIPELINE_STAGE_STARTED: "ifi:stream:market_flow.orchestration",
    EventType.PERSONAL_MARKET_FLOW_PIPELINE_STAGE_STARTED: "ifi:personal:market_flow.orchestration",
    EventType.MARKET_FLOW_PIPELINE_STAGE_COMPLETED: "ifi:stream:market_flow.orchestration",
    EventType.PERSONAL_MARKET_FLOW_PIPELINE_STAGE_COMPLETED: "ifi:personal:market_flow.orchestration",
    EventType.MARKET_FLOW_PIPELINE_STAGE_FAILED: "ifi:stream:market_flow.orchestration",
    EventType.PERSONAL_MARKET_FLOW_PIPELINE_STAGE_FAILED: "ifi:personal:market_flow.orchestration",
    EventType.MARKET_FLOW_PIPELINE_COMPLETED: "ifi:stream:market_flow.orchestration",
    EventType.PERSONAL_MARKET_FLOW_PIPELINE_COMPLETED: "ifi:personal:market_flow.orchestration",
    EventType.MARKET_FLOW_PIPELINE_FAILED: "ifi:stream:market_flow.orchestration",
    EventType.PERSONAL_MARKET_FLOW_PIPELINE_FAILED: "ifi:personal:market_flow.orchestration",
    EventType.MARKET_FLOW_WINDOW_OPENED: "ifi:stream:market_flow.windows",
    EventType.PERSONAL_MARKET_FLOW_WINDOW_OPENED: "ifi:personal:market_flow.windows",
    EventType.MARKET_FLOW_WINDOW_UPDATED: "ifi:stream:market_flow.windows",
    EventType.PERSONAL_MARKET_FLOW_WINDOW_UPDATED: "ifi:personal:market_flow.windows",
    EventType.MARKET_FLOW_WINDOW_CLOSED: "ifi:stream:market_flow.windows",
    EventType.PERSONAL_MARKET_FLOW_WINDOW_CLOSED: "ifi:personal:market_flow.windows",
    EventType.MARKET_FLOW_WINDOW_FINALIZED: "ifi:stream:market_flow.windows",
    EventType.PERSONAL_MARKET_FLOW_WINDOW_FINALIZED: "ifi:personal:market_flow.windows",
    EventType.MARKET_FLOW_WINDOW_REBUILD_REQUESTED: "ifi:stream:market_flow.windows",
    EventType.PERSONAL_MARKET_FLOW_WINDOW_REBUILD_REQUESTED: "ifi:personal:market_flow.windows",
    EventType.MARKET_FLOW_WINDOW_REBUILT: "ifi:stream:market_flow.windows",
    EventType.PERSONAL_MARKET_FLOW_WINDOW_REBUILT: "ifi:personal:market_flow.windows",
    EventType.MARKET_FLOW_SCHEDULER_DEGRADED: "ifi:stream:market_flow.windows",
    EventType.PERSONAL_MARKET_FLOW_SCHEDULER_DEGRADED: "ifi:personal:market_flow.windows",
    EventType.MARKET_FLOW_REPLAY_STARTED: "ifi:stream:market_flow.replay",
    EventType.PERSONAL_MARKET_FLOW_REPLAY_STARTED: "ifi:personal:market_flow.replay",
    EventType.MARKET_FLOW_REPLAY_CHECKPOINTED: "ifi:stream:market_flow.replay",
    EventType.PERSONAL_MARKET_FLOW_REPLAY_CHECKPOINTED: "ifi:personal:market_flow.replay",
    EventType.MARKET_FLOW_REPLAY_PAUSED: "ifi:stream:market_flow.replay",
    EventType.PERSONAL_MARKET_FLOW_REPLAY_PAUSED: "ifi:personal:market_flow.replay",
    EventType.MARKET_FLOW_REPLAY_RESUMED: "ifi:stream:market_flow.replay",
    EventType.PERSONAL_MARKET_FLOW_REPLAY_RESUMED: "ifi:personal:market_flow.replay",
    EventType.MARKET_FLOW_REPLAY_COMPLETED: "ifi:stream:market_flow.replay",
    EventType.PERSONAL_MARKET_FLOW_REPLAY_COMPLETED: "ifi:personal:market_flow.replay",
    EventType.MARKET_FLOW_REPLAY_FAILED: "ifi:stream:market_flow.replay",
    EventType.PERSONAL_MARKET_FLOW_REPLAY_FAILED: "ifi:personal:market_flow.replay",
    EventType.MARKET_FLOW_REPLAY_CANCELLED: "ifi:stream:market_flow.replay",
    EventType.PERSONAL_MARKET_FLOW_REPLAY_CANCELLED: "ifi:personal:market_flow.replay",
    EventType.MARKET_FLOW_REBUILD_REQUESTED: "ifi:stream:market_flow.replay",
    EventType.PERSONAL_MARKET_FLOW_REBUILD_REQUESTED: "ifi:personal:market_flow.replay",
    EventType.MARKET_FLOW_REBUILD_COMPLETED: "ifi:stream:market_flow.replay",
    EventType.PERSONAL_MARKET_FLOW_REBUILD_COMPLETED: "ifi:personal:market_flow.replay",
    EventType.FUNDAMENTAL_FILING_RECEIVED: "ifi:stream:fundamental.events",
    EventType.FUNDAMENTAL_FINANCIALS_UPDATED: "ifi:stream:fundamental.events",
    EventType.FUNDAMENTAL_SHAREHOLDING_UPDATED: "ifi:stream:fundamental.events",
    EventType.FUNDAMENTAL_MATERIAL_EVENT_DETECTED: "ifi:stream:fundamental.events",
    EventType.FUNDAMENTAL_METRICS_CALCULATED: "ifi:stream:fundamental.events",
    EventType.FUNDAMENTAL_ANOMALY_DETECTED: "ifi:stream:fundamental.events",
    EventType.FUNDAMENTAL_DOCUMENT_RECEIVED: "ifi:stream:fundamental.events",
    EventType.FUNDAMENTAL_DOCUMENT_EXTRACTED: "ifi:stream:fundamental.events",
    EventType.FUNDAMENTAL_EVIDENCE_VERIFIED: "ifi:stream:fundamental.events",
    EventType.FUNDAMENTAL_EVIDENCE_DISPUTED: "ifi:stream:fundamental.events",
    EventType.FUNDAMENTAL_EVIDENCE_FAILED: "ifi:stream:fundamental.events",
    EventType.AGENT_EXECUTION_STARTED: "ifi:stream:agent.events",
    EventType.AGENT_EXECUTION_COMPLETED: "ifi:stream:agent.events",
    EventType.AGENT_EXECUTION_FAILED: "ifi:stream:agent.events",
    EventType.MARKET_DATA_QUALITY_WARNING: "ifi:stream:agent.events",
    EventType.INSTITUTIONAL_FLOW_UPDATED: "ifi:stream:market_flow.events",
    EventType.INSTITUTIONAL_ACCUM_DIST_DETECTED: "ifi:stream:market_flow.events",
    EventType.RISK_EVALUATION_COMPLETED: "ifi:stream:risk.events",
    EventType.RISK_LIMIT_BREACHED: "ifi:stream:risk.events",
    EventType.PAPER_ORDER_CREATED: "ifi:stream:paper.execution",
    EventType.PAPER_ORDER_APPROVED: "ifi:stream:paper.execution",
    EventType.PAPER_ORDER_REJECTED: "ifi:stream:paper.execution",
    EventType.PAPER_ORDER_FILLED: "ifi:stream:paper.execution",
    EventType.PAPER_ORDER_CANCELLED: "ifi:stream:paper.execution",
    EventType.PAPER_POSITION_UPDATED: "ifi:stream:paper.portfolio",
    EventType.PAPER_PORTFOLIO_UPDATED: "ifi:stream:paper.portfolio",
    EventType.BACKTEST_RUN_STARTED: "ifi:stream:backtesting.events",
    EventType.BACKTEST_RUN_COMPLETED: "ifi:stream:backtesting.events",
    EventType.BACKTEST_RUN_FAILED: "ifi:stream:backtesting.events",
    EventType.SURVEILLANCE_CYCLE_COMPLETED: "ifi:stream:surveillance.events",
    EventType.SURVEILLANCE_ALERT_GENERATED: "ifi:stream:surveillance.alerts",
    EventType.SURVEILLANCE_ALERT_RESOLVED: "ifi:stream:surveillance.alerts",
    EventType.SURVEILLANCE_ALERT_ACKNOWLEDGED: "ifi:stream:surveillance.alerts",
    EventType.SURVEILLANCE_ALERT_DISMISSED: "ifi:stream:surveillance.alerts",
    EventType.PERSONAL_SURVEILLANCE_ALERT_GENERATED: "ifi:personal:surveillance.alerts",
    EventType.PERSONAL_SURVEILLANCE_ALERT_RESOLVED: "ifi:personal:surveillance.alerts",
}


class AgentEvent(BaseModel):
    """Versioned event envelope for Redis Streams transport."""

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    event_type: EventType
    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    correlation_id: str = Field(default_factory=lambda: str(uuid4()))
    source_agent_id: str = Field(min_length=1)
    idempotency_key: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    def resolved_idempotency_key(self) -> str:
        """Return explicit idempotency key or fall back to event_id."""
        return self.idempotency_key or self.event_id

    @property
    def stream_name(self) -> str:
        """Return the target Redis Stream name for this event type."""
        return STREAM_NAMES[self.event_type]

    def to_stream_fields(self) -> dict[str, str]:
        """Serialize event envelope to flat string fields for Redis XADD."""
        return {
            "event_id": self.event_id,
            "event_type": self.event_type.value,
            "schema_version": self.schema_version,
            "timestamp": self.timestamp.isoformat(),
            "correlation_id": self.correlation_id,
            "source_agent_id": self.source_agent_id,
            "idempotency_key": self.resolved_idempotency_key(),
            "payload": json.dumps(self.payload, default=str),
        }

    @classmethod
    def from_stream_fields(cls, fields: dict[str, str]) -> "AgentEvent":
        """Deserialize an AgentEvent from Redis XREAD/XREADGROUP string fields."""
        raw_payload = fields.get("payload", "{}")
        payload = json.loads(raw_payload) if isinstance(raw_payload, str) else raw_payload
        return cls(
            event_id=fields["event_id"],
            event_type=EventType(fields["event_type"]),
            schema_version=fields.get("schema_version", "1.0.0"),
            timestamp=datetime.fromisoformat(fields["timestamp"]),
            correlation_id=fields["correlation_id"],
            source_agent_id=fields["source_agent_id"],
            idempotency_key=fields.get("idempotency_key"),
            payload=payload,
        )

