export interface DashboardEnvelope<T = any> {
  request_id: string;
  operating_mode: string;
  platform_name: string;
  safety_flags: Record<string, boolean>;
  generated_at_utc: string;
  cache_meta: Record<string, any>;
  data: T;
}

export interface OverviewCardMetric {
  key: string;
  label: string;
  value: string;
  sublabel: string;
  status: string;
}

export interface SubsystemHealthItem {
  subsystem: string;
  display_name: string;
  status: string;
  research_verdict?: string | null;
  records_count: number;
  last_activity_utc?: string | null;
  diagnostic_message: string;
}

export interface OverviewData {
  market_session_status: string;
  current_ist_time: string;
  last_market_data_date?: string | null;
  overall_health: string;
  key_findings_warnings: string[];
  cards: OverviewCardMetric[];
  performance_chart_meta: Record<string, any>;
  equity_comparison_series: Array<Record<string, any>>;
  strategies_summary: Array<Record<string, any>>;
  subsystems_health: SubsystemHealthItem[];
}

export type RouteKey =
  | "home"
  | "assistant"
  | "portfolio"
  | "activity"
  | "research"
  | "settings"
  | "overview"
  | "agent"
  | "market"
  | "watchlist"
  | "backtests"
  | "strategy-research"
  | "intelligence"
  | "event-risk"
  | "paper-trading"
  | "trade-journal"
  | "execution"
  | "experiments"
  | "reports"
  | "observability";

export interface GeminiHealthStatus {
  status: string;
  configured: boolean;
  enabled: boolean;
  model: string;
  transport: string;
  validated_live: boolean;
  fallback_mode_active: boolean;
  message: string;
  checked_at_utc: string;
  latency_ms?: number | null;
}

export interface AgentPlanStep {
  step_no: number;
  title: string;
  tool_name: string;
  purpose: string;
  status: string;
}

export interface AgentToolCallItem {
  call_id: string;
  step_index: number;
  tool_name: string;
  permission: string;
  status: string;
  arguments: Record<string, any>;
  result_summary: Record<string, any>;
  error_message?: string | null;
  duration_ms: number;
  created_at_utc: string;
}

export interface AgentTimelineItem {
  event_id: string;
  seq_no: number;
  event_type: string;
  title: string;
  detail: Record<string, any>;
  created_at_utc: string;
}

export interface AgentRunResultData {
  session_id: string;
  parent_session_id?: string | null;
  user_objective: string;
  execution_mode: string;
  status: string;
  gemini_status: string;
  gemini_model?: string | null;
  paper_account_id: string;
  plan: {
    objective: string;
    paper_account_id: string;
    mode: string;
    steps: AgentPlanStep[];
    notes: string[];
  };
  decision: {
    final_action: string;
    selected_strategy?: string | null;
    selected_symbol?: string | null;
    strategy_adapted_from?: string | null;
    eligible_strategies: Array<Record<string, any>>;
    backtest_evidence?: Record<string, any> | null;
    risk_evaluation?: Record<string, any> | null;
    execution_summary?: Record<string, any> | null;
    news_context_checked: boolean;
    news_events_count: number;
    news_context_summary: string;
    plain_language_explanation: string;
    safety_notes: string[];
  };
  tool_calls: AgentToolCallItem[];
  timeline: AgentTimelineItem[];
  safety_flags: Record<string, any>;
  created_at_utc: string;
  completed_at_utc: string;
}


