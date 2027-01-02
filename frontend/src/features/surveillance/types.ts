export type AlertLifecycleState =
  | "DETECTED"
  | "VALIDATING"
  | "CONFIRMED"
  | "ACTIVE"
  | "RESOLVED"
  | "DISMISSED";

export type SurveillanceDirection = "BUY" | "SELL" | "NEUTRAL" | "UNKNOWN";

export type AlertSeverity = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";

export type ProvenanceKind =
  | "VERIFIED_EXECUTION"
  | "INFERRED_ACTIVITY"
  | "DELAYED"
  | "SYNTHETIC"
  | "UNAVAILABLE";

export type PolicyCategory =
  | "UNUSUAL_BUYING_ACTIVITY"
  | "UNUSUAL_SELLING_ACTIVITY"
  | "INCREASING_FLOW_STRENGTH"
  | "PERSISTENT_BUYING_ACTIVITY"
  | "PERSISTENT_SELLING_ACTIVITY"
  | "MULTI_TIMEFRAME_CONFIRMATION"
  | "SUDDEN_ACTIVITY_DETERIORATION"
  | "WATCHLIST_STOCK_ACTIVITY";

export type FeedEventKind =
  | "NEW_BUYING"
  | "NEW_SELLING"
  | "INCREASING_ACTIVITY"
  | "MTF_CONFIRMATION"
  | "PERSISTENT_SIGNAL"
  | "RESOLVED_ACTIVITY"
  | "WATCHLIST_ACTIVITY";

export interface DetectorContributionItem {
  detector_name: string;
  status: string;
  direction: SurveillanceDirection;
  observed_metric?: number | null;
  baseline_metric?: number | null;
  measured_deviation?: number | null;
  confidence_score: number;
  reason_codes: string[];
}

export interface TimeframeConfirmationItem {
  timeframe: string;
  direction: SurveillanceDirection;
  buying_strength: number;
  selling_strength: number;
  confirmed: boolean;
}

export interface ProvenancePayload {
  kind: ProvenanceKind;
  provider_code: string;
  data_classification: string;
  verified_execution: boolean;
  inferred_activity: boolean;
  delayed: boolean;
  synthetic: boolean;
  unavailable: boolean;
  source_watermark?: string | null;
  note: string;
}

export interface ActivityPattern {
  pattern: string;
  label: string;
  direction: SurveillanceDirection;
  confidence: number;
  timeframe: string;
}

/** Separates what was measured from what is inferred, and states freshness, reliability and gaps. */
export interface EvidenceDetail {
  patterns: ActivityPattern[];
  why: string[];
  measured: string[];
  inferred: string[];
  missing: string[];
  freshness: "FRESH" | "DELAYED" | "STALE" | "UNKNOWN";
  age_seconds: number | null;
  as_of: string | null;
  source_reliability: "HIGH" | "MEDIUM" | "LOW" | "NONE";
  source_reliability_reason: string;
  trade_level_source: boolean;
  has_baseline: boolean;
  supporting_detectors: number;
  opposing_detectors: number;
  agreeing_timeframes: string[];
  opposing_timeframes: string[];
  notice: string;
}

export interface SurveillanceIncident {
  incident_key: string;
  instrument_key: string;
  symbol: string;
  exchange: string;
  market: string;
  direction: SurveillanceDirection;
  lifecycle_state: AlertLifecycleState;
  severity: AlertSeverity;
  headline_category: PolicyCategory;
  categories: PolicyCategory[];
  alert_ids: string[];
  unread_count: number;
  activity_score: number;
  evidence_confidence: number;
  provenance_kind: ProvenanceKind;
  evidence: EvidenceDetail;
  first_detected_at: string;
  last_updated_at: string;
}

export interface SurveillanceStatusResponse {
  health_status: "HEALTHY" | "DEGRADED" | "PARTIAL_COVERAGE" | "IDLE";
  monitored_instruments: number;
  priority_watchlist_instruments: number;
  active_buying_alerts: number;
  active_selling_alerts: number;
  validating_alerts: number;
  resolved_alerts: number;
  unread_alerts: number;
  cycles_completed: number;
  last_processed_at: string | null;
  live_trading_enabled: boolean;
  coverage_notes: string[];
}

export interface SurveillanceStockState {
  instrument_key: string;
  symbol: string;
  exchange: string;
  market: string;
  provider_code: string;
  direction: SurveillanceDirection;
  buying_score: number;
  selling_score: number;
  activity_intensity: number;
  evidence_confidence: number;
  persistence_windows: number;
  watchlist_priority: boolean;
  active_alert_count: number;
  coverage_status: string;
  provenance_kind: ProvenanceKind;
  detector_contributions: DetectorContributionItem[];
  timeframe_confirmations: TimeframeConfirmationItem[];
  data_provenance: ProvenancePayload;
  evidence?: EvidenceDetail;
  last_evaluated_at: string;
}

export interface SurveillanceAlert {
  alert_id: string;
  owner_user_id: string;
  access_scope: string;
  data_classification: string;
  fingerprint: string;
  symbol: string;
  exchange: string;
  market: string;
  instrument_key: string;
  direction: SurveillanceDirection;
  category: PolicyCategory;
  severity: AlertSeverity;
  lifecycle_state: AlertLifecycleState;
  activity_score: number;
  buying_score: number;
  selling_score: number;
  evidence_confidence: number;
  activity_intensity: number;
  watchlist_priority: boolean;
  triggering_detector: string;
  policy_id?: string | null;
  policy_version: string;
  activation_reason: string;
  resolution_reason?: string | null;
  detector_contributions: DetectorContributionItem[];
  timeframe_confirmations: TimeframeConfirmationItem[];
  data_provenance: ProvenancePayload;
  evidence?: EvidenceDetail;
  provenance_kind: ProvenanceKind;
  is_read: boolean;
  acknowledged_at?: string | null;
  acknowledged_by?: string | null;
  resolved_at?: string | null;
  dismissed_at?: string | null;
  first_detected_at: string;
  last_updated_at: string;
  cooldown_until?: string | null;
}

export interface AlertHistoryEntry {
  history_id: string;
  alert_id: string;
  previous_state: AlertLifecycleState | null;
  new_state: AlertLifecycleState;
  triggering_detector: string;
  policy_version: string;
  reason: string;
  actor: string;
  evidence_snapshot: Record<string, unknown>;
  recorded_at: string;
}

export interface AlertStats {
  total: number;
  unread: number;
  detected: number;
  validating: number;
  confirmed: number;
  active: number;
  resolved: number;
  dismissed: number;
  buy_active: number;
  sell_active: number;
  watchlist_active: number;
}

export interface AlertPolicy {
  id: string;
  name: string;
  category: PolicyCategory;
  policy_version: string;
  enabled: boolean;
  min_activity_score: number;
  min_evidence_confidence: number;
  min_detectors: number;
  min_timeframes: number;
  persistence_windows: number;
  cooldown_seconds: number;
  watchlist_only: boolean;
  severity: AlertSeverity;
  owner_user_id?: string | null;
}

export interface SurveillancePreference {
  owner_user_id: string;
  alerts_enabled: boolean;
  buy_alerts_enabled: boolean;
  sell_alerts_enabled: boolean;
  min_activity_score: number;
  min_evidence_confidence: number;
  min_persistence_windows: number;
  min_timeframes: number;
  cooldown_seconds: number;
  watchlist_priority_boost: boolean;
  watchlist_only_alerts: boolean;
  muted_symbols: string[];
  updated_at: string;
}

export interface SurveillanceWatchlistItem {
  id: string;
  watchlist_id: string;
  instrument_key: string;
  symbol: string;
  exchange: string;
  market: string;
  priority_level: number;
  notes?: string | null;
  direction: SurveillanceDirection;
  latest_activity_score: number;
  buying_score: number;
  selling_score: number;
  evidence_confidence: number;
  active_alert_count: number;
  created_at: string;
}

export interface SurveillanceWatchlist {
  id: string;
  owner_user_id: string;
  name: string;
  description?: string | null;
  access_scope: string;
  is_default: boolean;
  items: SurveillanceWatchlistItem[];
  created_at: string;
  updated_at: string;
}

export interface SurveillanceFeedItem {
  event_id: string;
  timestamp: string;
  kind: FeedEventKind;
  symbol: string;
  exchange: string;
  instrument_key: string;
  direction: SurveillanceDirection;
  headline: string;
  summary: string;
  activity_score: number;
  evidence_confidence: number;
  watchlist_priority: boolean;
  provenance_kind: ProvenanceKind;
  alert_id?: string | null;
  lifecycle_state?: AlertLifecycleState | null;
}

export interface StockInvestigationResponse {
  stock: SurveillanceStockState;
  alerts: SurveillanceAlert[];
  alert_history: AlertHistoryEntry[];
  watchlist_memberships: string[];
}
