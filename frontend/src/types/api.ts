export interface ApiErrorDetail {
  code: string;
  message: string;
  details?: Record<string, unknown>;
}

export class ApiError extends Error {
  status: number;
  code: string;
  isNetworkError: boolean;

  constructor(status: number, code: string, message: string, isNetworkError = false) {
    super(message);
    this.status = status;
    this.code = code;
    this.isNetworkError = isNetworkError;
  }
}

export interface TokenPairResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in_seconds: number;
}

export interface UserProfile {
  user_id: string;
  email: string;
  username: string;
  status: string;
  is_super_admin: boolean;
  roles: string[];
  permissions: string[];
  last_login_at?: string | null;
  created_at?: string;
}

export interface HealthDependencyStatus {
  status: string;
  connected?: boolean;
  timescaledb_installed?: boolean;
  timescaledb_version?: string | null;
  latency_ms?: number | null;
  error?: string | null;
}

export interface PlatformHealthResponse {
  status: string;
  application: {
    name: string;
    version: string;
    environment: string;
    status: string;
  };
  dependencies: {
    database: HealthDependencyStatus;
    redis: HealthDependencyStatus;
  };
  timestamp: string;
}

export interface MonitoringHealthResponse {
  service_status: string;
  processing_status: string;
  database_healthy: boolean;
  redis_healthy: boolean;
  active_alerts: number;
  warnings: string[];
  checked_at: string;
}

export interface AgentTelemetryItem {
  agent_id: string;
  role: string;
  state: string;
  health_status: string;
  execution_count: number;
  failure_count: number;
  retry_count: number;
  last_execution_id: string | null;
  last_successful_execution_at: string | null;
  last_duration_ms: number;
  last_error: string | null;
  last_output?: Record<string, unknown>;
  last_warnings?: string[];
}

export interface SchedulerSnapshot {
  registered_jobs: number;
  enabled_jobs: number;
  disabled_jobs: number;
  workers_registered: number;
  workers_running: number;
  worker_unavailable_warning: boolean;
  missed_schedules: number;
  failed_schedules: number;
  repeated_failure_jobs?: string[];
  last_execution_at: string | null;
  next_scheduled_execution_at: string | null;
  avg_execution_duration_ms: number;
}

export interface RiskPaperSnapshot {
  risk_evaluations: number;
  risk_rejections: number;
  paper_orders: number;
  simulated_fills: number;
  failed_executions: number;
  stale_price_rejections: number;
  duplicate_order_preventions: number;
  ledger_integrity_ok: boolean;
  avg_execution_latency_ms: number;
}

export interface BacktestCoverageResponse {
  shared_market_candles: number;
  personal_market_candles: number;
  shared_flow_signals: number;
  genuine_historical_data_available: boolean;
  note: string;
}

export interface EntitlementItem {
  id?: string;
  provider_code: string;
  entitlement_name: string;
  access_scope: string;
  authorization_status: string;
  data_classification: string;
  allowed_storage?: boolean;
  allowed_retention?: boolean;
  allowed_internal_analytics?: boolean;
  allowed_ml_training?: boolean;
  allowed_backtesting?: boolean;
  allowed_paper_trading: boolean;
  allowed_team_display?: boolean;
  allowed_redistribution?: boolean;
  allowed_derived_team_display?: boolean;
  allowed_export?: boolean;
  allowed_commercial_use?: boolean;
  valid_from?: string | null;
  valid_until?: string | null;
  authorization_reference?: string | null;
  notes?: string | null;
  reviewed_at?: string | null;
  reviewed_by?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface MarketDefinition {
  market: string;
  asset_classes: string[];
  exchanges: string[];
}

export interface ExchangeDefinition {
  id?: number | null;
  exchange_code: string;
  exchange_name: string;
  market: string;
  country: string;
  timezone: string;
  currency: string;
  supported_asset_classes: string[];
  is_active: boolean;
}

export interface InstrumentItem {
  id: number | string;
  exchange_id?: number;
  exchange?: ExchangeDefinition | null;
  market: string;
  asset_class: string;
  symbol?: string;
  trading_symbol?: string;
  canonical_symbol?: string;
  exchange_code?: string;
  name?: string | null;
  isin?: string | null;
  exchange_instrument_id?: string | null;
  base_asset?: string | null;
  quote_asset?: string | null;
  currency?: string;
  lot_size?: string | number | null;
  tick_size?: string | number | null;
  contract_multiplier?: string | number | null;
  expiry_date?: string | null;
  status?: string;
  sector?: string | null;
  is_active?: boolean;
  metadata?: Record<string, unknown>;
  first_seen_at?: string;
  last_seen_at?: string;
  created_at?: string;
  updated_at?: string;
}

export interface InstrumentListResponse {
  items: InstrumentItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface DiscoveryRunItem {
  id: number;
  provider_code: string;
  exchange_code: string;
  market: string;
  started_at: string;
  completed_at?: string | null;
  status: string;
  instruments_discovered: number;
  instruments_created: number;
  instruments_updated: number;
  instruments_rejected: number;
  error_summary?: string | null;
  metadata?: Record<string, unknown>;
}

export interface DiscoveryRunListResponse {
  items: DiscoveryRunItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface StreamMetricItem {
  stream_name: string;
  length: number;
  pending_count: number;
}

export interface RiskHealthResponse {
  status: string;
  paper_trading_only: boolean;
  live_trading_enabled: boolean;
  config_version: string;
}

export interface PaperAccountItem {
  account_id: string;
  name: string;
  base_currency: string;
  initial_capital: string;
  cash_balance: string;
  realized_pnl: string;
  status?: string;
  created_at?: string;
}

export interface BacktestRunItem {
  run_id: string;
  config_id: string;
  idempotency_key: string;
  status: string;
  market: string;
  timeframe: string;
  provider_code: string;
  is_synthetic: boolean;
  data_coverage_pct: number;
  quality_warnings: string[];
  performance: Record<string, number | string | null>;
  started_at: string;
  completed_at?: string | null;
}

export interface RegimeObservationItem {
  symbol: string;
  timestamp: string;
  regime: string;
  config_version: string;
  inputs: Record<string, unknown>;
  explanation: string;
}

export interface AdminAuditLogItem {
  audit_id: string;
  event_type: string;
  actor_user_id: string | null;
  target_user_id: string | null;
  correlation_id: string | null;
  outcome: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface MonitoringConsumerItem {
  consumer_name: string;
  group_name: string;
  stream_name: string;
  is_active: boolean;
  pending_messages: number;
  oldest_pending_age_seconds: number;
  last_activity_at: string | null;
  inactivity_seconds: number;
  inactive_warning: boolean;
}

export interface EventConsumerItem {
  stream_name: string;
  group_name: string;
  consumer_name: string;
  last_active_at: string | null;
  processed_count: number;
  acknowledged_count: number;
  pending_count: number;
  lag: number;
}

export interface EventHealthResponse {
  status: string;
  processing_version: string;
  dlq_count: number;
  metrics: {
    messages_published: number;
    messages_processed: number;
    messages_acknowledged: number;
    idempotent_duplicates_skipped: number;
    pending_messages_claimed: number;
    retry_scheduled_count: number;
    dlq_count: number;
    replays_executed: number;
    replays_blocked_entitlement: number;
    personal_events_isolated: number;
    avg_ack_latency_ms: number;
    last_successful_processing: string | null;
  };
}

export interface SystemInfoResponse {
  name: string;
  version: string;
  environment: string;
  api_prefix: string;
  python_version: string;
  trading_modes: {
    paper_trading_enabled: boolean;
    live_trading_enabled: boolean;
  };
  docs_enabled: boolean;
}

export interface InstrumentProviderItem {
  provider_code: string;
  provider_name: string;
  version: string;
  supported_markets: string[];
  supported_exchanges: string[];
  supports_pagination: boolean;
  supports_incremental_discovery: boolean;
  is_enabled: boolean;
}

export interface ProviderWebSocketStatus {
  running: boolean;
  connected: boolean;
  authenticated?: boolean;
  entitlement_available?: boolean | null;
  streams_count?: number;
  subscribed_symbols?: string[];
  subscriptions?: Record<string, unknown>;
  feed?: string;
  buffered_messages?: number;
  messages_received?: number;
  dropped_duplicates?: number;
  duplicates_dropped?: number;
  reconnect_count?: number;
  circuit_breaker_state?: string;
  connected_at?: string | null;
  last_message_at?: string | null;
  last_heartbeat_at?: string | null;
  last_error?: string | null;
}

export interface IngestionStatusResponse {
  provider_code: string;
  enabled: boolean;
  initial_symbols: string[];
  initial_timeframes: string[];
  historical_days_default: number;
  rate_limits?: {
    used_weight_1m?: number | null;
    retry_after_seconds?: number | null;
    last_rate_limited_at?: string | null;
    total_rate_limit_hits?: number;
  };
  websocket?: ProviderWebSocketStatus;
  stored_candles_total?: number;
  stored_trades_total?: number;
}

export interface BinanceHealthResponse {
  provider_code: string;
  enabled: boolean;
  healthy: boolean;
  latency_ms?: number | null;
  message: string;
  rate_limits?: IngestionStatusResponse["rate_limits"];
}

export interface TwelveDataHealthResponse {
  provider_code: string;
  healthy: boolean;
  latency_ms?: number | null;
  message: string;
  checked_at?: string | null;
  enabled: boolean;
  entitlement?: {
    provider_code?: string;
    plan_name?: string;
    daily_credit_limit?: number | null;
    per_minute_credit_limit?: number | null;
    ws_entitled?: boolean | null;
    coverage_limitations?: string | null;
  };
}

export interface TwelveDataIngestionResponse {
  provider_code: string;
  enabled: boolean;
  watchlist?: string[];
  stored_candles: number;
  websocket?: ProviderWebSocketStatus;
}

export interface AlpacaHealthResponse {
  provider_code: string;
  healthy: boolean;
  latency_ms?: number | null;
  message: string;
  checked_at?: string | null;
  enabled: boolean;
  entitlement?: {
    provider_code?: string;
    plan_tier?: string;
    permitted_feed?: string;
    sip_entitled?: boolean;
    max_ws_symbols?: number;
    max_historical_rpm?: number;
    historical_delay_minutes?: number;
    coverage_limitations?: string | null;
  };
}

export interface AlpacaIngestionResponse {
  provider_code: string;
  enabled: boolean;
  feed?: string;
  watchlist?: string[];
  stored_candles: number;
  stored_quotes?: number;
  websocket?: ProviderWebSocketStatus;
}

export interface UpstoxStatusResponse {
  provider_code?: string;
  enabled?: boolean;
  access_mode?: string;
  feed_version?: string;
  has_token?: boolean;
  entitlement?: {
    provider_code?: string;
    registered?: boolean;
    authorization_status?: string | null;
    access_scope?: string | null;
    data_classification?: string | null;
    is_expired?: boolean;
    is_effectively_authorized?: boolean;
    reason?: string;
  } | null;
  websocket?: ProviderWebSocketStatus;
  restricted?: boolean;
  restriction_reason?: string;
}

export interface UpstoxMarketDataStatusResponse {
  provider_code?: string;
  data_classification?: string;
  personal_candles?: number;
  personal_quotes?: number;
  personal_depth_snapshots?: number;
  restricted?: boolean;
  restriction_reason?: string;
}

export interface BacktestSignalSummaryResponse {
  summary: {
    total_signals: number;
    directional_hits: number;
    directional_accuracy: number | null;
    avg_forward_returns_by_horizon?: Record<string, number | null>;
    false_positive_rate: number | null;
    by_strength_bucket?: Record<string, unknown>;
    by_regime?: Record<string, unknown>;
  };
  items: Array<Record<string, unknown>>;
  total: number;
}

